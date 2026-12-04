from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import desc, func
from sqlalchemy.orm import Query as SQLQuery
from sqlalchemy.orm import Session

from database.models import AIDestination, Department, Finding, Request, User
from database.session import get_db
from security.dependencies import get_current_user, require_role

router = APIRouter()


def _scope_requests(query: SQLQuery, current_user: User) -> SQLQuery:
    if current_user.role.upper() == "EMPLOYEE":
        return query.filter(Request.user_id == current_user.id)
    return query


@router.get("/overview")
def get_overview_stats(
    days: int = Query(default=7, ge=1, le=365),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)

    request_query = _scope_requests(
        db.query(Request).filter(Request.created_at >= cutoff), current_user
    )
    total_requests = request_query.count()

    decision_query = _scope_requests(
        db.query(Request.final_action, func.count(Request.id)).filter(
            Request.created_at >= cutoff
        ),
        current_user,
    )
    decisions = decision_query.group_by(Request.final_action).all()
    decisions_breakdown = {
        decision[0] or "UNKNOWN": decision[1] for decision in decisions
    }

    average_query = _scope_requests(
        db.query(func.avg(Request.risk_score)).filter(Request.created_at >= cutoff),
        current_user,
    )
    avg_risk = average_query.scalar() or 0.0

    return {
        "total_requests": total_requests,
        "decisions": decisions_breakdown,
        "average_risk": round(avg_risk, 2),
    }


@router.get("/requests")
def get_requests(
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = db.query(Request, AIDestination.name, User.username).outerjoin(
        AIDestination, Request.destination_id == AIDestination.id
    ).outerjoin(User, Request.user_id == User.id)
    query = _scope_requests(query, current_user)

    requests = (
        query.order_by(desc(Request.created_at))
        .offset(skip)
        .limit(limit)
        .all()
    )

    return [
        {
            "id": request.id,
            "user_id": request.user_id,
            "username": username or f"User {request.user_id}",
            "destination_id": request.destination_id,
            "ai_model": ai_name or "Unknown AI",
            "status": request.status,
            "final_action": request.final_action,
            "risk_score": request.risk_score,
            "created_at": (
                request.created_at.replace(tzinfo=timezone.utc)
                if request.created_at
                else None
            ),
        }
        for request, ai_name, username in requests
    ]


@router.get("/findings")
def get_findings_stats(
    days: int = Query(default=7, ge=1, le=365),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)

    query = db.query(Finding.category, func.count(Finding.id)).join(
        Request, Finding.request_id == Request.id
    ).filter(Request.created_at >= cutoff)
    query = _scope_requests(query, current_user)

    findings = query.group_by(Finding.category).all()
    return [{"category": finding[0], "count": finding[1]} for finding in findings]


@router.get("/users")
def get_users_risk(
    days: int = Query(default=30, ge=1, le=365),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(["ADMIN", "ANALYST"])),
):
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    user_risks = (
        db.query(
            User.username,
            Department.name,
            func.count(Request.id).label("total_requests"),
            func.avg(Request.risk_score).label("avg_risk"),
        )
        .outerjoin(Department, User.department_id == Department.id)
        .join(Request, User.id == Request.user_id)
        .filter(Request.created_at >= cutoff)
        .group_by(User.username, Department.name)
        .all()
    )

    return [
        {
            "username": row[0],
            "department": row[1] or "General",
            "total_requests": row[2],
            "avg_risk": round(row[3] or 0.0, 2),
        }
        for row in user_risks
    ]


@router.get("/requests/{request_id}/findings")
def get_request_findings(
    request_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    request = db.get(Request, request_id)
    if not request:
        raise HTTPException(status_code=404, detail="Request not found")
    if (
        current_user.role.upper() == "EMPLOYEE"
        and request.user_id != current_user.id
    ):
        raise HTTPException(status_code=404, detail="Request not found")

    findings = db.query(Finding).filter(Finding.request_id == request_id).all()
    return [
        {
            "id": finding.id,
            "category": finding.category,
            "severity": (
                "CRITICAL"
                if finding.confidence > 0.8
                else ("HIGH" if finding.confidence > 0.5 else "LOW")
            ),
            "description": (
                f"Detected potential {finding.category} "
                f"(confidence: {finding.confidence * 100:.1f}%). "
                f"Redacted content: {finding.evidence}"
                if finding.evidence
                else (
                    f"Detected potential {finding.category} "
                    f"(confidence: {finding.confidence * 100:.1f}%)."
                )
            ),
        }
        for finding in findings
    ]


@router.get("/critical")
def get_critical_requests(
    limit: int = Query(default=5, ge=1, le=50),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = db.query(Request, AIDestination.name, User.username).outerjoin(
        AIDestination, Request.destination_id == AIDestination.id
    ).outerjoin(User, Request.user_id == User.id).filter(
        Request.final_action == "BLOCK"
    )
    query = _scope_requests(query, current_user)

    requests = query.order_by(desc(Request.created_at)).limit(limit).all()
    return [
        {
            "id": request.id,
            "user_id": request.user_id,
            "username": username or f"User {request.user_id}",
            "destination_id": request.destination_id,
            "ai_model": ai_name or "Unknown AI",
            "status": request.status,
            "final_action": request.final_action,
            "risk_score": request.risk_score,
            "created_at": (
                request.created_at.replace(tzinfo=timezone.utc)
                if request.created_at
                else None
            ),
        }
        for request, ai_name, username in requests
    ]
