import logging
from typing import Any, Dict, List, Optional, TypedDict

from langgraph.graph import END, StateGraph

from .reasoning_agent import ReasoningAgent

logger = logging.getLogger(__name__)


class AgentState(TypedDict):
    text: str
    findings: List[Dict[str, Any]]
    existing_findings: List[Dict[str, Any]]
    status: str


class GraphOrchestrator:
    def __init__(self):
        self.reasoning_agent = ReasoningAgent()
        self.graph = self._build_graph()

    def _build_graph(self):
        builder = StateGraph(AgentState)
        builder.add_node("reason", self._reasoning_node)
        builder.set_entry_point("reason")
        builder.add_edge("reason", END)
        return builder.compile()

    def _reasoning_node(self, state: AgentState) -> Dict[str, Any]:
        """Invoke the reasoning agent, degrading gracefully if it is unavailable."""
        logger.info("Invoking LLM reasoning agent...")
        try:
            findings = self.reasoning_agent.invoke(state["text"], state.get("existing_findings", []))
            return {"findings": findings, "status": "COMPLETED"}
        except Exception as exc:
            # Do not fabricate a risk finding on failure, and never leak the
            # exception text (which can contain prompt content) into findings.
            logger.error("LangGraph reasoning failed: %s", exc)
            return {"findings": [], "status": "FAILED"}

    def analyze(self, text: str, existing_findings: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
        initial_state = {
            "text": text, 
            "findings": [], 
            "existing_findings": existing_findings or [],
            "status": "INITIALIZED"
        }
        try:
            final_state = self.graph.invoke(initial_state)
            return final_state.get("findings", [])
        except Exception as exc:
            logger.error("Total graph failure: %s", exc)
            return []
