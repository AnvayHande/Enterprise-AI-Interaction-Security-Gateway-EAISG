from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from database.models import Appeal, AuditLog, Request, User
from datetime import datetime, timezone
from database.session import get_db
from security.dependencies import get_current_user, require_role

router = APIRouter(tags=["Reviews & Appeals"])


class ReviewDecision(BaseModel):
    action: Literal["ALLOW", "BLOCK"]
    reason: Optional[str] = Field(default=None, max_length=500)


class AppealCreate(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


class AppealDecision(BaseModel):
    decision: Literal["APPROVED", "REJECTED"]
    reason: Optional[str] = Field(default=None, max_length=500)


def _audit(
    db: Session,
    actor: User,
    event_type: str,
    target_id: str,
    metadata: dict,
) -> None:
    db.add(
        AuditLog(
            event_type=event_type,
            actor_id=actor.id,
            target_id=target_id,
            meta_data=metadata,
        )
    )


@router.get("/pending")
def get_pending_reviews(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(["ADMIN", "ANALYST"])),
):
    stmt = select(Request).where(Request.final_action == "APPROVAL_PENDING")
    requests = db.execute(stmt).scalars().all()
    return [
        {
            "id": request.id,
            "user_id": request.user_id,
            "risk_score": request.risk_score,
            "created_at": request.created_at,
        }
        for request in requests
    ]


@router.post("/{request_id}/approve")
def approve_pending_request(
    request_id: int,
    decision: ReviewDecision,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(["ADMIN", "ANALYST"])),
):
    request = db.get(Request, request_id)
    if not request:
        raise HTTPException(status_code=404, detail="Request not found")
    if request.final_action != "APPROVAL_PENDING":
        raise HTTPException(status_code=400, detail="Request is not pending approval")

    request.final_action = decision.action
    request.status = "PROCESSED"
    request.reviewed_at = datetime.now(timezone.utc)
    _audit(
        db,
        current_user,
        "MANUAL_REVIEW_DECISION",
        str(request.id),
        {
            "action": decision.action,
            "reason": decision.reason,
            "reviewer_id": current_user.id,
            "note": "Content is not retained; the user must resubmit after approval.",
        },
    )
    db.commit()
    return {
        "status": "success",
        "new_action": decision.action,
        "message": "Decision recorded. The user must resubmit the prompt.",
    }


@router.post("/{request_id}/appeal")
def submit_appeal(
    request_id: int,
    appeal: AppealCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    request = db.get(Request, request_id)
    if not request:
        raise HTTPException(status_code=404, detail="Request not found")
    if request.user_id != current_user.id:
        raise HTTPException(
            status_code=403, detail="Cannot appeal someone else's request"
        )
    if request.final_action != "BLOCK":
        raise HTTPException(
            status_code=400, detail="Only blocked requests can be appealed"
        )

    existing = (
        db.query(Appeal)
        .filter(
            Appeal.request_id == request_id,
            Appeal.user_id == current_user.id,
            Appeal.status == "PENDING",
        )
        .first()
    )
    if existing:
        raise HTTPException(
            status_code=400, detail="A pending appeal already exists for this request"
        )

    new_appeal = Appeal(
        request_id=request_id,
        user_id=current_user.id,
        reason=appeal.reason.strip(),
        status="PENDING",
    )
    db.add(new_appeal)
    db.flush()
    _audit(
        db,
        current_user,
        "APPEAL_SUBMITTED",
        str(request.id),
        {"appeal_id": new_appeal.id, "reason": appeal.reason},
    )
    db.commit()
    return {"status": "success", "appeal_id": new_appeal.id}


@router.get("/appeals")
def list_appeals(
    status_filter: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(["ADMIN", "ANALYST"])),
):
    query = db.query(Appeal, User.username).join(
        User, Appeal.user_id == User.id
    )
    if status_filter:
        query = query.filter(Appeal.status == status_filter.strip().upper())

    rows = query.order_by(Appeal.created_at.desc()).all()
    return [
        {
            "id": appeal.id,
            "request_id": appeal.request_id,
            "username": username,
            "reason": appeal.reason,
            "status": appeal.status,
            "reviewer_id": appeal.reviewer_id,
            "created_at": appeal.created_at,
        }
        for appeal, username in rows
    ]


@router.post("/appeals/{appeal_id}/resolve")
def resolve_appeal(
    appeal_id: int,
    decision: AppealDecision,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(["ADMIN", "ANALYST"])),
):
    appeal = db.get(Appeal, appeal_id)
    if not appeal:
        raise HTTPException(status_code=404, detail="Appeal not found")
    if appeal.status != "PENDING":
        raise HTTPException(status_code=400, detail="Appeal is already resolved")

    appeal.status = decision.decision
    appeal.reviewer_id = current_user.id

    request = db.get(Request, appeal.request_id)
    if request and decision.decision == "APPROVED":
        request.final_action = "ALLOW"
        request.status = "PROCESSED"
        request.reviewed_at = datetime.now(timezone.utc)

    _audit(
        db,
        current_user,
        "APPEAL_RESOLVED",
        str(appeal.request_id),
        {
            "appeal_id": appeal.id,
            "decision": decision.decision,
            "reason": decision.reason,
            "reviewer_id": current_user.id,
        },
    )
    db.commit()
    return {
        "status": "success",
        "appeal_status": appeal.status,
        "request_action": request.final_action if request else None,
    }
