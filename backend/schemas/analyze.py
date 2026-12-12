from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class PromptAnalyzeRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=100_000)
    destination_id: int = Field(ge=1)
    ai_model: Optional[str] = Field(default=None, max_length=100)


class FindingSchema(BaseModel):
    category: str
    confidence: float = Field(ge=0.0, le=1.0)
    detector_source: str
    evidence: Optional[str] = None
    explanation: Optional[str] = None
    start_idx: Optional[int] = None
    end_idx: Optional[int] = None


class EmployeeFindingSchema(BaseModel):
    """Minimal finding info for employees - no evidence or offsets."""
    category: str
    detector_source: str


class AnalyzeResponse(BaseModel):
    request_id: int
    final_action: str
    risk_score: float
    findings: List[FindingSchema]
    aggregation_breakdown: Optional[Dict[str, Any]] = None
    sanitized_content: Optional[str] = None
    provider_response: Optional[str] = None
    provider_used: Optional[int] = None
    response_findings: List[FindingSchema] = Field(default_factory=list)
    response_action: Optional[str] = None


class EmployeeAnalyzeResponse(BaseModel):
    """Minimal response for employees - action + generic reason only."""
    request_id: int
    final_action: str
    risk_score: float
    findings: List[EmployeeFindingSchema]
    reason: str
    sanitized_content: Optional[str] = None
    provider_response: Optional[str] = None
    provider_used: Optional[int] = None
    response_findings: List[EmployeeFindingSchema] = Field(default_factory=list)
    response_action: Optional[str] = None
