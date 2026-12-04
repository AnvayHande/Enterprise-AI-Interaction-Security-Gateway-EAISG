import logging
import os
from typing import Any, Dict, List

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

        if self.is_available:
            os.environ["OPENAI_API_KEY"] = self.api_key
            self.llm = ChatOpenAI(
                model="gpt-3.5-turbo",
                temperature=0.0,
                api_key=self.api_key,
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

Text to analyse:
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
            logger.warning("OPENAI_API_KEY not found; LLM reasoning layer is disabled.")

    def invoke(self, text: str) -> List[Dict[str, Any]]:
        if not self.is_available:
            # Returning an empty list keeps the deterministic/ML decision intact.
            return []

        try:
            result = self.chain.invoke({"text": text})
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
