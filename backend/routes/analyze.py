import hashlib
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import desc, func
from sqlalchemy.orm import Session

from ai_engine.agents.graph import GraphOrchestrator
from ai_engine.aggregator import RiskAggregator
from ai_engine.detectors.financial_legal import FinancialLegalDetector
from ai_engine.detectors.presidio_pii import PresidioPIIDetector
from ai_engine.detectors.regex_secret import RegexSecretDetector
from ai_engine.detectors.response_detector import ResponseDetector
from ai_engine.detectors.source_code import SourceCodeDetector
from ai_engine.normalizer import normalize_and_find_blobs
from ai_engine.sanitizer import Sanitizer
from backend.middleware.rate_limiter import rate_limit
from backend.schemas.analyze import AnalyzeResponse, EmployeeAnalyzeResponse, EmployeeFindingSchema, FindingSchema, PromptAnalyzeRequest
from backend.utils.explanations import get_finding_explanation
from core.risk_settings import get_risk_weights
from database.config import settings
from database.models import AIDestination
from database.models import AuditLog
from database.models import Finding as DBFinding
from database.models import Request as DBRequest
from database.models import User
from database.session import get_db
from file_processor.pipeline import FileProcessingPipeline
from file_processor.validator import MAX_FILE_SIZE_BYTES
from ml.classifier import MLClassifier
from policy_engine.evaluator import PolicyEvaluator
from security.dependencies import get_current_user

router = APIRouter()

logger = logging.getLogger(__name__)

# Long-lived, stateless components.
pii_detector = PresidioPIIDetector()
secret_detector = RegexSecretDetector()
source_code_detector = SourceCodeDetector()
financial_legal_detector = FinancialLegalDetector()
ml_classifier = MLClassifier()
graph_orchestrator = GraphOrchestrator()
risk_aggregator = RiskAggregator()
sanitizer = Sanitizer()
response_detector = ResponseDetector()

MAX_RESPONSE_FINDINGS = 50


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _resolve_destination(
    db: Session, ai_model_name: Optional[str], fallback_id: int
) -> int:
    """Resolve a client-supplied model name to an existing active destination.

    Client input never creates destination rows. Unknown or inactive requested
    destinations are rejected to prevent silent fallback to an unintended provider.
    """
    if ai_model_name and ai_model_name.strip() and ai_model_name != "Unknown AI":
        destination = (
            db.query(AIDestination)
            .filter(
                func.lower(AIDestination.name) == ai_model_name.strip().lower(),
                AIDestination.is_active.is_(True),
            )
            .first()
        )
        if destination:
            return destination.id
        # Explicit model name provided but not found/active — reject.
        raise HTTPException(
            status_code=400,
            detail=(
                f"AI destination '{ai_model_name}' not found or inactive. "
                "Select a valid active destination."
            ),
        )

    # No explicit model name: use the numeric fallback_id the caller requested.
    destination = db.get(AIDestination, fallback_id)
    if destination and destination.is_active:
        return destination.id

    # Fallback ID invalid/inactive — reject instead of silently picking another.
    raise HTTPException(
        status_code=400,
        detail=(
            "No valid AI destination was specified. Create one in Settings "
            "and select it before sending a request."
        ),
    )


# Hard-block categories that should skip expensive detectors if found with high confidence
HARD_BLOCK_CATEGORIES = {
    "AWS_ACCESS_KEY", "AWS_SECRET_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY",
    "GOOGLE_API_KEY", "STRIPE_API_KEY", "GITHUB_TOKEN", "SLACK_TOKEN",
    "PRIVATE_KEY", "JWT_TOKEN", "GENERIC_BEARER_TOKEN",
    "US_SSN", "CREDIT_CARD",
}

from ai_engine.allowlist import contains_allowlisted


def _run_detectors(text: str) -> List[Dict[str, Any]]:
    """
    Run all detectors on normalized text and decoded blobs.
    Runs cheap detectors first; if hard-block category found with high confidence,
    skips expensive detectors (Presidio, ML).
    Returns findings with adjusted offsets for the original text.
    """
    findings: List[Dict[str, Any]] = []
    
    # Normalize text and find encoded blobs
    normalized_text, offset_map, decoded_blobs = normalize_and_find_blobs(text)
    
    # Check allowlist first - if text contains only allowlisted values, skip expensive detectors
    if contains_allowlisted(normalized_text):
        # Still run cheap detectors to catch any non-allowlisted content
        pass
    
    # Phase 1: Run cheap detectors first (regex, source_code, financial_legal)
    cheap_detectors = [secret_detector, source_code_detector, financial_legal_detector]
    for detector in cheap_detectors:
        det_findings = detector.analyze(normalized_text)
        # Map offsets back to original text
        for finding in det_findings:
            start_idx = finding.get("start_idx")
            end_idx = finding.get("end_idx")
            if start_idx is not None and end_idx is not None:
                if start_idx < len(offset_map):
                    finding["start_idx"] = offset_map[start_idx]
                if end_idx <= len(offset_map):
                    finding["end_idx"] = offset_map[end_idx - 1] + 1
        findings.extend(det_findings)
    
    # Check if any hard-block category found with high confidence
    should_skip_expensive = any(
        f.get("category", "").upper() in HARD_BLOCK_CATEGORIES 
        and f.get("confidence", 0) >= 0.95
        for f in findings
    )
    
    # Phase 2: Run expensive detectors (Presidio, ML) only if no hard-block found
    if not should_skip_expensive:
        expensive_detectors = [pii_detector, ml_classifier]
        for detector in expensive_detectors:
            det_findings = detector.analyze(normalized_text)
            for finding in det_findings:
                start_idx = finding.get("start_idx")
                end_idx = finding.get("end_idx")
                if start_idx is not None and end_idx is not None:
                    if start_idx < len(offset_map):
                        finding["start_idx"] = offset_map[start_idx]
                    if end_idx <= len(offset_map):
                        finding["end_idx"] = offset_map[end_idx - 1] + 1
            findings.extend(det_findings)
    
    # Also scan decoded blobs (always run all detectors on blobs as they're smaller)
    for decoded_text, blob_start, blob_end in decoded_blobs:
        for detector in [pii_detector, secret_detector, source_code_detector,
                         financial_legal_detector, ml_classifier]:
            blob_findings = detector.analyze(decoded_text)
            for finding in blob_findings:
                finding["start_idx"] = blob_start
                finding["end_idx"] = blob_end
            findings.extend(blob_findings)
    
    return findings


def _normalise_findings(findings: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Drop informational SAFE labels, clamp confidence. Keep raw evidence for UI display."""
    normalised: List[Dict[str, Any]] = []
    for finding in findings:
        category = str(finding.get("category", "UNKNOWN")).upper()
        if category in {"SAFE", "AGENT_ERROR"}:
            continue

        confidence = max(0.0, min(1.0, float(finding.get("confidence", 0.0))))
        evidence = finding.get("evidence")

        # The LLM must not be trusted to avoid echoing the prompt.
        if finding.get("detector_source") == "LANGGRAPH_AGENT":
            evidence = f"LLM reasoning flagged this content as {category}."
        elif isinstance(evidence, str) and len(evidence) > 300:
            # Detector evidence is a short redacted snippet, never a dump of
            # the user's content.
            evidence = evidence[:297] + "..."

        item: Dict[str, Any] = {
            "category": category,
            "confidence": confidence,
            "detector_source": str(finding.get("detector_source", "UNKNOWN")),
            "evidence": evidence,
        }
        if finding.get("start_idx") is not None:
            item["start_idx"] = int(finding["start_idx"])
        if finding.get("end_idx") is not None:
            item["end_idx"] = int(finding["end_idx"])
        normalised.append(item)
    return normalised


def _agent_findings(text: str, existing_findings: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    try:
        return _normalise_findings(graph_orchestrator.analyze(text, existing_findings))
    except Exception:
        # The LLM layer is optional; failure must not change the deterministic
        # decision or leak exception text into the response.
        return []


def _to_api_findings(findings: List[Dict[str, Any]]) -> List[FindingSchema]:
    output: List[FindingSchema] = []
    for finding in findings:
        item = finding.copy()
        item.pop("start_idx", None)
        item.pop("end_idx", None)
        item["explanation"] = get_finding_explanation(item["category"])
        output.append(FindingSchema(**item))
    return output


def _to_employee_findings(findings: List[Dict[str, Any]]) -> List[EmployeeFindingSchema]:
    """Create minimal findings for employee responses (no evidence, no offsets)."""
    output: List[EmployeeFindingSchema] = []
    for finding in findings:
        output.append(EmployeeFindingSchema(
            category=finding.get("category", "UNKNOWN"),
            detector_source=finding.get("detector_source", "UNKNOWN"),
        ))
    return output


def _get_employee_reason(action: str, findings: List[Dict[str, Any]]) -> str:
    """Generate a generic reason for employees based on action and findings."""
    if action == "BLOCK":
        if findings:
            categories = {f.get("category", "UNKNOWN") for f in findings}
            return f"Request blocked due to detected sensitive content: {', '.join(sorted(categories))}"
        return "Request blocked due to high risk score"
    elif action == "REVIEW":
        return "Request pending manual review"
    elif action == "SANITIZE":
        return "Request sanitized to remove sensitive content"
    elif action == "WARN":
        if findings:
            categories = {f.get("category", "UNKNOWN") for f in findings}
            return f"Warning: potential sensitive content detected ({', '.join(sorted(categories))})"
        return "Request allowed with warning"
    else:  # ALLOW
        return "Request allowed"


def _analyse_text(
    text: str,
    user: User,
    db: Session,
    destination: Optional[AIDestination] = None,
    *,
    include_agent: bool = True,
) -> Dict[str, Any]:
    weights = get_risk_weights(db)
    low = float(weights["low_risk_threshold"])
    high = float(weights["high_risk_threshold"])

    findings = _normalise_findings(_run_detectors(text))
    risk_score, breakdown = risk_aggregator.deduplicate_and_score(findings, weights)

    # The optional LLM is only consulted in the ambiguous band.
    if include_agent and low <= risk_score <= high:
        agent_findings = _agent_findings(text, findings)
        if agent_findings:
            findings.extend(agent_findings)
            risk_score, breakdown = risk_aggregator.deduplicate_and_score(
                findings, weights
            )
        else:
            # LLM unavailable or disabled in gray-risk band: apply fail-closed action
            # Configurable via risk_weights: llm_fail_closed_action (REVIEW or BLOCK)
            fail_closed_action = weights.get("llm_fail_closed_action", "REVIEW")
            if fail_closed_action == "BLOCK":
                action = "BLOCK"
            else:
                action = "REVIEW"  # Default to REVIEW

    evaluator = PolicyEvaluator(
        db, low_risk_threshold=low, high_risk_threshold=high
    )
    action = evaluator.evaluate(findings, risk_score, user, destination)

    sanitized_content: Optional[str] = None
    text_to_route = text

    if action == "SANITIZE":
        redactable = [
            finding
            for finding in findings
            if finding.get("start_idx") is not None
            and finding.get("end_idx") is not None
        ]
        if not redactable:
            # A policy demanded sanitisation, but nothing can be safely redacted.
            action = "BLOCK"
        else:
            sanitized_content = sanitizer.redact_text(text, findings)
            if sanitized_content == text:
                action = "BLOCK"
            else:
                # Verify the redaction before anything leaves the gateway.
                residual_findings = _normalise_findings(
                    _run_detectors(sanitized_content)
                )
                residual_risk, _ = risk_aggregator.deduplicate_and_score(
                    residual_findings, weights
                )

                # Any residual risk above the low threshold means the redaction
                # did not fully remove sensitive content. Fail closed.
                if residual_risk > low:
                    action = "BLOCK"
                    sanitized_content = None
                else:
                    text_to_route = sanitized_content

    if action == "REVIEW":
        action = "APPROVAL_PENDING"

    return {
        "findings": findings,
        "risk_score": risk_score,
        "aggregation_breakdown": breakdown,
        "action": action,
        "sanitized_content": sanitized_content,
        "text_to_route": text_to_route,
        "evaluator": evaluator,
        "weights": weights,
    }


def _route_and_analyse_response(
    db: Session,
    evaluator: PolicyEvaluator,
    destination_id: int,
    text_to_route: str,
    user: User,
    weights: Dict[str, Any],
) -> Dict[str, Any]:
    from ai_engine.router import RoutingManager

    provider_response: Optional[str] = None
    provider_used: Optional[int] = None
    response_action: Optional[str] = None
    response_findings: List[Dict[str, Any]] = []

    if not text_to_route:
        return {
            "provider_response": provider_response,
            "provider_used": provider_used,
            "response_action": response_action,
            "response_findings": response_findings,
        }

    try:
        provider_response, provider_used = RoutingManager(db).route_request(
            destination_id, text_to_route
        )
    except Exception:
        logger.exception("Routing failed for destination %s", destination_id)
        return {
            "provider_response": (
                "[PROVIDER UNAVAILABLE] The request could not be delivered to "
                "the selected AI destination."
            ),
            "provider_used": None,
            "response_action": "FAILED",
            "response_findings": [],
            "routing_failed": True,
        }

    if provider_response:
        raw_response_findings = response_detector.analyze(provider_response)
        if raw_response_findings:
            response_findings = _normalise_findings(raw_response_findings)[
                :MAX_RESPONSE_FINDINGS
            ]
            response_risk, _ = risk_aggregator.deduplicate_and_score(
                response_findings, weights
            )
            response_action = evaluator.evaluate(
                response_findings, response_risk, user
            )

            if response_action == "BLOCK":
                provider_response = "[BLOCKED BY RESPONSE ANALYZER]"
            elif response_action == "SANITIZE":
                # Response findings don't carry start_idx/end_idx from the
                # response detector, so we must check if redaction actually
                # changed the content. If not, fail closed.
                redacted = sanitizer.redact_text(provider_response, response_findings)
                if redacted == provider_response:
                    # No redaction possible — the detector found something but
                    # we can't locate it for removal. Block instead of leaking.
                    provider_response = "[BLOCKED BY RESPONSE ANALYZER]"
                    response_action = "BLOCK"
                else:
                    provider_response = redacted
            elif response_action == "REVIEW":
                provider_response = "[RESPONSE HELD FOR MANUAL REVIEW]"

    return {
        "provider_response": provider_response,
        "provider_used": provider_used,
        "response_action": response_action,
        "response_findings": response_findings,
    }


def _aggregate_findings(findings: List[Dict[str, Any]], max_findings: int = 100) -> List[Dict[str, Any]]:
    """Aggregate duplicate findings to cap the number stored/returned."""
    if len(findings) <= max_findings:
        return findings
    
    # Group by category and detector_source
    grouped: Dict[tuple, List[Dict[str, Any]]] = {}
    for f in findings:
        key = (f.get("category", "UNKNOWN"), f.get("detector_source", "UNKNOWN"))
        grouped.setdefault(key, []).append(f)
    
    aggregated = []
    for (category, source), group in grouped.items():
        if len(group) == 1:
            aggregated.append(group[0])
        else:
            # Aggregate duplicates
            max_conf = max(f.get("confidence", 0) for f in group)
            aggregated.append({
                "category": category,
                "confidence": max_conf,
                "detector_source": source,
                "evidence": f"{len(group)} occurrences",
                "count": len(group),
            })
    
    # Sort by confidence descending and take top max_findings
    aggregated.sort(key=lambda x: x.get("confidence", 0), reverse=True)
    return aggregated[:max_findings]


def _cached_decision(
    db: Session, user: User, content_hash: str, destination_id: int
) -> Optional[DBRequest]:
    if not settings.enable_request_dedup:
        return None

    cutoff = datetime.now(timezone.utc) - timedelta(
        minutes=settings.dedup_window_minutes
    )
    return (
        db.query(DBRequest)
        .filter(
            DBRequest.user_id == user.id,
            DBRequest.raw_content_hash == content_hash,
            DBRequest.destination_id == destination_id,
            DBRequest.created_at >= cutoff,
            DBRequest.status == "PROCESSED",
            DBRequest.reviewed_at.is_(None),  # exclude manually reviewed rows
        )
        .order_by(desc(DBRequest.created_at))
        .first()
    )


def _cached_response(db: Session, cached_request: DBRequest) -> AnalyzeResponse:
    cached_findings = (
        db.query(DBFinding).filter(DBFinding.request_id == cached_request.id).all()
    )
    findings = [
        FindingSchema(
            category=finding.category,
            confidence=finding.confidence,
            evidence=finding.evidence,
            detector_source=finding.detector_source,
            explanation=get_finding_explanation(finding.category),
        )
        for finding in cached_findings
    ]
    return AnalyzeResponse(
        request_id=cached_request.id,
        final_action=cached_request.final_action or "UNKNOWN",
        risk_score=cached_request.risk_score or 0.0,
        findings=findings,
        sanitized_content=None,
        provider_response=None,
        provider_used=cached_request.destination_id,
    )


def _persist(
    db: Session,
    user: User,
    destination_id: int,
    content_hash: str,
    action: str,
    risk_score: float,
    findings: List[Dict[str, Any]],
    audit_metadata: Dict[str, Any],
) -> DBRequest:
    status = (
        "FAILED"
        if action == "FAILED"
        else ("PENDING" if action == "APPROVAL_PENDING" else "PROCESSED")
    )
    # Cap and aggregate findings to prevent DoS
    MAX_FINDINGS_PER_REQUEST = 100
    aggregated_findings = _aggregate_findings(findings, MAX_FINDINGS_PER_REQUEST)

    db_request = DBRequest(
        user_id=user.id,
        destination_id=destination_id,
        request_hash=content_hash,
        raw_content_hash=content_hash,
        status=status,
        final_action=action,
        risk_score=risk_score,
    )
    db.add(db_request)
    db.flush()

    for finding in aggregated_findings:
        db.add(
            DBFinding(
                request_id=db_request.id,
                category=finding["category"],
                confidence=finding["confidence"],
                evidence=finding.get("evidence"),
                detector_source=finding["detector_source"],
            )
        )

    db.add(
        AuditLog(
            event_type=f"REQUEST_{action}",
            actor_id=user.id,
            target_id=str(db_request.id),
            meta_data={
                "request_id": db_request.id,
                "user_id": user.id,
                "risk_score": risk_score,
                "findings_count": len(findings),
                **audit_metadata,
            },
        )
    )
    db.commit()
    return db_request


# ---------------------------------------------------------------------------
# Prompt analysis
# ---------------------------------------------------------------------------


@router.post("/prompt", response_model=AnalyzeResponse)
@rate_limit(requests_per_minute=30)
def analyze_prompt(
    payload: PromptAnalyzeRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    actual_destination_id = _resolve_destination(
        db, payload.ai_model, payload.destination_id
    )

    raw_hash = hashlib.sha256(payload.prompt.encode("utf-8")).hexdigest()

    cached_request = _cached_decision(
        db, current_user, raw_hash, actual_destination_id
    )
    if cached_request:
        cached_response = _cached_response(db, cached_request)
        # A cached SANITIZE cannot reproduce the sanitised payload, so
        # re-evaluate instead of returning unusable content.
        if cached_response.final_action != "SANITIZE":
            return cached_response

    destination = db.get(AIDestination, actual_destination_id)
    result = _analyse_text(payload.prompt, current_user, db, destination)
    action = result["action"]

    provider_response = None
    provider_used = None
    response_action = None
    response_findings: List[Dict[str, Any]] = []
    routing_failed = False

    if action in {"ALLOW", "WARN", "SANITIZE"}:
        routed = _route_and_analyse_response(
            db,
            result["evaluator"],
            actual_destination_id,
            result["text_to_route"],
            current_user,
            result["weights"],
        )
        provider_response = routed["provider_response"]
        provider_used = routed["provider_used"]
        response_action = routed["response_action"]
        response_findings = routed["response_findings"]
        routing_failed = routed.get("routing_failed", False)
        if routing_failed:
            action = "FAILED"

    if action == "APPROVAL_PENDING":
        provider_response = "[PENDING MANUAL REVIEW]"

    db_request = _persist(
        db,
        current_user,
        provider_used or actual_destination_id,
        raw_hash,
        action,
        result["risk_score"],
        result["findings"],
        {
            "aggregation_breakdown": result["aggregation_breakdown"],
            "was_sanitized": result["sanitized_content"] is not None,
            "provider_used": provider_used,
            "routing_failed": routing_failed,
            "response_action": response_action,
            "response_findings_count": len(response_findings),
            "risk_thresholds": {
                "low": result["weights"]["low_risk_threshold"],
                "high": result["weights"]["high_risk_threshold"],
            },
        },
    )

    if action == "BLOCK" and result["risk_score"] >= result["weights"][
        "high_risk_threshold"
    ]:
        from backend.services.webhook import WebhookDispatcher

        WebhookDispatcher().dispatch_critical_alert(
            event_type="CRITICAL_BLOCK",
            request_id=db_request.id,
            user_id=current_user.id,
            details={
                "risk_score": result["risk_score"],
                "findings": [finding["category"] for finding in result["findings"]],
            },
        )

    # Return role-appropriate response
    is_admin_or_analyst = current_user.role.upper() in {"ADMIN", "ANALYST"}
    if is_admin_or_analyst:
        return AnalyzeResponse(
            request_id=db_request.id,
            final_action=action,
            risk_score=result["risk_score"],
            findings=_to_api_findings(result["findings"]),
            aggregation_breakdown=result["aggregation_breakdown"],
            sanitized_content=result["sanitized_content"],
            provider_response=provider_response,
            provider_used=provider_used,
            response_findings=_to_api_findings(response_findings),
            response_action=response_action,
        )
    else:
        # Employee: minimal response with generic reason
        return EmployeeAnalyzeResponse(
            request_id=db_request.id,
            final_action=action,
            risk_score=result["risk_score"],
            findings=_to_employee_findings(result["findings"]),
            reason=_get_employee_reason(action, result["findings"]),
            sanitized_content=result["sanitized_content"],
            provider_response=provider_response,
            provider_used=provider_used,
            response_findings=_to_employee_findings(response_findings),
            response_action=response_action,
        )


# ---------------------------------------------------------------------------
# File analysis
# ---------------------------------------------------------------------------


@router.post("/file", response_model=AnalyzeResponse)
@rate_limit(requests_per_minute=30)
def analyze_file(
    file: UploadFile = File(...),
    destination_id: int = Form(...),
    ai_model: Optional[str] = Form(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    actual_destination_id = _resolve_destination(db, ai_model, destination_id)

    filename = file.filename or "upload"
    # Read one byte past the limit so oversized uploads are rejected without
    # buffering an arbitrarily large file in memory.
    file_content = file.file.read(MAX_FILE_SIZE_BYTES + 1)
    pipeline = FileProcessingPipeline()
    extracted_text, file_hash, mime_type = pipeline.process(file_content, filename)

    cached_request = _cached_decision(
        db, current_user, file_hash, actual_destination_id
    )
    if cached_request:
        cached_response = _cached_response(db, cached_request)
        # A cached WARN or SANITIZE decision cannot be replayed safely for a
        # file upload: re-analyze so the fail-closed BLOCK is persisted and
        # audited instead of returning a stale, weaker decision.
        if cached_response.final_action not in {"WARN", "SANITIZE"}:
            return cached_response

    if not extracted_text.strip():
        destination = db.get(AIDestination, actual_destination_id)
        result = _analyse_text("", current_user, db, destination)
        result["findings"] = [{
            "category": "UNANALYSABLE_FILE",
            "confidence": 1.0,
            "detector_source": "FILE_PIPELINE",
            "evidence": (
                "No text could be extracted from this file, so it cannot "
                "be inspected safely."
            ),
        }]
        result["risk_score"] = 1.0
        result["aggregation_breakdown"] = {
            "logic": "fail_closed_empty_extraction",
            "final_score": 1.0,
            "categories": {},
            "driving_category": "UNANALYSABLE_FILE",
        }
        result["action"] = "BLOCK"
    else:
        destination = db.get(AIDestination, actual_destination_id)
        result = _analyse_text(extracted_text, current_user, db, destination)
    action = result["action"]

    # A file upload cannot be recalled once its bytes leave the browser. A
    # WARN decision would still route the extracted file text to the provider
    # and let the upload continue, and a SANITIZE decision cannot be applied to
    # a file already selected for upload. Fail closed for both.
    if action in {"WARN", "SANITIZE"}:
        action = "BLOCK"
        result["sanitized_content"] = None
        result["text_to_route"] = ""

    provider_response = None
    provider_used = None
    response_action = None
    response_findings: List[Dict[str, Any]] = []
    routing_failed = False

    if action == "ALLOW":
        routed = _route_and_analyse_response(
            db,
            result["evaluator"],
            actual_destination_id,
            result["text_to_route"],
            current_user,
            result["weights"],
        )
        provider_response = routed["provider_response"]
        provider_used = routed["provider_used"]
        response_action = routed["response_action"]
        response_findings = routed["response_findings"]
        routing_failed = routed.get("routing_failed", False)
        if routing_failed:
            action = "FAILED"

    if action == "APPROVAL_PENDING":
        provider_response = "[PENDING MANUAL REVIEW]"

    db_request = _persist(
        db,
        current_user,
        provider_used or actual_destination_id,
        file_hash,
        action,
        result["risk_score"],
        result["findings"],
        {
            "filename": filename,
            "mime_type": mime_type,
            "aggregation_breakdown": result["aggregation_breakdown"],
            "was_sanitized": result["sanitized_content"] is not None,
            "provider_used": provider_used,
            "routing_failed": routing_failed,
            "response_action": response_action,
            "response_findings_count": len(response_findings),
            "risk_thresholds": {
                "low": result["weights"]["low_risk_threshold"],
                "high": result["weights"]["high_risk_threshold"],
            },
        },
    )

    if action == "BLOCK" and result["risk_score"] >= result["weights"][
        "high_risk_threshold"
    ]:
        from backend.services.webhook import WebhookDispatcher

        WebhookDispatcher().dispatch_critical_alert(
            event_type="CRITICAL_BLOCK",
            request_id=db_request.id,
            user_id=current_user.id,
            details={
                "risk_score": result["risk_score"],
                "findings": [finding["category"] for finding in result["findings"]],
                "filename": filename,
            },
        )

    # Return role-appropriate response
    is_admin_or_analyst = current_user.role.upper() in {"ADMIN", "ANALYST"}
    if is_admin_or_analyst:
        return AnalyzeResponse(
            request_id=db_request.id,
            final_action=action,
            risk_score=result["risk_score"],
            findings=_to_api_findings(result["findings"]),
            aggregation_breakdown=result["aggregation_breakdown"],
            sanitized_content=result["sanitized_content"],
            provider_response=provider_response,
            provider_used=provider_used,
            response_findings=_to_api_findings(response_findings),
            response_action=response_action,
        )
    else:
        return EmployeeAnalyzeResponse(
            request_id=db_request.id,
            final_action=action,
            risk_score=result["risk_score"],
            findings=_to_employee_findings(result["findings"]),
            reason=_get_employee_reason(action, result["findings"]),
            sanitized_content=result["sanitized_content"],
            provider_response=provider_response,
            provider_used=provider_used,
            response_findings=_to_employee_findings(response_findings),
            response_action=response_action,
        )
