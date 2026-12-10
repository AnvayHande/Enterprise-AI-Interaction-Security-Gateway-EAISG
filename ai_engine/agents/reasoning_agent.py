import logging
import os
from typing import Any, Dict, List, Optional

from langchain_core.output_parsers import JsonOutputParser
from langchain_core.prompts import PromptTemplate
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field

from database.config import settings

logger = logging.getLogger(__name__)


class FindingResponse(BaseModel):
    category: str = Field(
        description=(
            "The risk category: SAFE, FINANCIAL, LEGAL, PII, SOURCE_CODE, "
            "CREDENTIALS, or OTHER_RISK"
        )
    )
    confidence: float = Field(description="Confidence score between 0.0 and 1.0")
    evidence: str = Field(description="A short explanation, never raw sensitive text")


class ReasoningAgent:
    def __init__(self):
        self.api_key = settings.openai_api_key or os.getenv("OPENAI_API_KEY")
        self.is_available = bool(self.api_key)
        # Opt-in via setting (default False for safety)
        self.enabled = getattr(settings, 'enable_llm_reasoning', False)

        if self.is_available and self.enabled:
            os.environ["OPENAI_API_KEY"] = self.api_key
            self.llm = ChatOpenAI(
                model="gpt-3.5-turbo",
                temperature=0.0,
                api_key=self.api_key,
                timeout=8,  # 8 second timeout
                max_retries=1,  # Only 1 retry
            )
            self.parser = JsonOutputParser(pydantic_object=FindingResponse)
            self.prompt = PromptTemplate(
                template="""
You are an expert Enterprise Data Security Analyst.
Determine if the following text contains sensitive organisational data,
credentials, source code, legal matters, or PII.

Return a JSON object with your findings. If the text is harmless, return the
category SAFE with high confidence. Never repeat raw sensitive values in the
evidence field; describe them instead.

Text to analyse (already redacted for known secrets):
{text}

{format_instructions}
""",
                input_variables=["text"],
                partial_variables={
                    "format_instructions": self.parser.get_format_instructions()
                },
            )
            self.chain = self.prompt | self.llm | self.parser
        else:
            if not self.enabled:
                logger.info("LLM reasoning layer is disabled (enable_llm_reasoning=False).")
            else:
                logger.warning("OPENAI_API_KEY not found; LLM reasoning layer is disabled.")

    def invoke(self, text: str, existing_findings: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
        if not self.is_available or not self.enabled:
            # Returning an empty list keeps the deterministic/ML decision intact.
            return []

        # Redact already-detected spans and truncate input
        processed_text = self._prepare_text_for_llm(text, existing_findings or [])

        try:
            result = self.chain.invoke({"text": processed_text})
            category = str(result.get("category", "UNKNOWN")).upper()
            return [
                {
                    "category": category,
                    "confidence": float(result.get("confidence", 0.0)),
                    "detector_source": "LANGGRAPH_AGENT",
                    # The model is instructed not to echo secrets, but never
                    # trust that instruction with sensitive prompt content.
                    "evidence": f"LLM reasoning flagged this content as {category}.",
                }
            ]
        except Exception as exc:
            logger.error("ReasoningAgent LLM failure: %s", exc)
            raise

    def _prepare_text_for_llm(self, text: str, existing_findings: List[Dict[str, Any]]) -> str:
        """
        Redact spans already detected by deterministic detectors and truncate.
        """
        # Sort findings by start_idx descending so we can redact from end to start
        sorted_findings = sorted(
            [f for f in existing_findings if f.get("start_idx") is not None and f.get("end_idx") is not None],
            key=lambda x: x["start_idx"],
            reverse=True
        )
        
        processed = text
        for finding in sorted_findings:
            start = finding["start_idx"]
            end = finding["end_idx"]
            if 0 <= start < end <= len(processed):
                processed = processed[:start] + "[REDACTED]" + processed[end:]
        
        # Truncate to reasonable size for LLM (8k chars max)
        MAX_LLM_CHARS = 8000
        if len(processed) > MAX_LLM_CHARS:
            processed = processed[:MAX_LLM_CHARS] + "... [TRUNCATED]"
        
        return processed
