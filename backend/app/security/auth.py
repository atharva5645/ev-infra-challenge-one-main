"""Firebase identity verification; application roles come only from SQL."""
from datetime import datetime, timezone
import json
import os

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AuditEvent, Officer
from app.db.session import get_db

DEMO_UID = "demo-officer-01"
DEMO_EMAIL = "planner@demo.gov.in"
def _resolve_auth_mode() -> str:
    explicit = os.getenv("AUTH_MODE", "").strip().lower()
    if explicit:
        return explicit
    env_name = (os.getenv("ENV") or os.getenv("NODE_ENV") or "").strip().lower()
    has_firebase = bool(os.getenv("FIREBASE_SERVICE_ACCOUNT_JSON") or os.getenv("GOOGLE_APPLICATION_CREDENTIALS"))
    if env_name != "production" and not has_firebase:
        return "demo"
    return "firebase"


AUTH_MODE = _resolve_auth_mode()


async def _demo_officer(request: Request, db: AsyncSession) -> Officer:
    if request.headers.get("X-Demo-User-ID") != DEMO_UID:
        raise HTTPException(401, "A valid demo session is required.")
    officer = (await db.execute(select(Officer).where(Officer.firebase_uid == DEMO_UID))).scalar_one_or_none()
    if officer is None:
        officer = Officer(
            firebase_uid=DEMO_UID, email=DEMO_EMAIL, name="Government Planning Officer",
            role="planning_officer", approval_status="approved", is_active=1,
        )
        db.add(officer)
        await db.flush()
        db.add(AuditEvent(actor_officer_id=officer.id, event_type="LOGIN_RECORDED", event_metadata={"mode": "demo"}))
        await db.commit()
        await db.refresh(officer)
    elif officer.role != "planning_officer" or officer.approval_status != "approved" or not officer.is_active:
        officer.role = "planning_officer"
        officer.approval_status = "approved"
        officer.is_active = 1
        officer.updated_at = datetime.now(timezone.utc)
        await db.commit()
    return officer


def initialize_firebase() -> None:
    import firebase_admin
    from firebase_admin import credentials

    if not firebase_admin._apps:
        secret = os.getenv("FIREBASE_SERVICE_ACCOUNT_JSON")
        credential = credentials.Certificate(json.loads(secret)) if secret else None
        firebase_admin.initialize_app(credential)


def verify_firebase_token(token: str) -> dict:
    """Separated for test injection. Firebase Admin verifies signature, audience and expiry."""
    from firebase_admin import auth

    initialize_firebase()
    return auth.verify_id_token(token, check_revoked=True)


async def identified_officer(request: Request, db: AsyncSession = Depends(get_db)) -> Officer:
    if AUTH_MODE == "demo":
        return await _demo_officer(request, db)
    authorization = request.headers.get("Authorization", "")
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise HTTPException(401, "A Firebase ID token is required.", headers={"WWW-Authenticate": "Bearer"})
    try:
        identity = verify_firebase_token(token.strip())
    except Exception as exc:
        raise HTTPException(401, "Invalid or expired Firebase ID token.", headers={"WWW-Authenticate": "Bearer"}) from exc
    uid, email = identity.get("uid"), identity.get("email")
    if not uid or not email or identity.get("email_verified") is not True:
        raise HTTPException(403, "A verified email address is required.")

    officer = (await db.execute(select(Officer).where(Officer.firebase_uid == uid))).scalar_one_or_none()
    if officer is None:
        officer = Officer(
            firebase_uid=uid, email=email, name=identity.get("name") or email,
            role="planning_officer", approval_status="pending", is_active=1,
        )
        db.add(officer)
        await db.flush()
        db.add(AuditEvent(actor_officer_id=officer.id, event_type="LOGIN_RECORDED", event_metadata={"status": "pending"}))
        await db.commit()
        await db.refresh(officer)
    elif officer.email != email:
        # A changed verified identity must be reviewed before access continues.
        officer.email = email
        officer.approval_status = "pending"
        officer.updated_at = datetime.now(timezone.utc)
        await db.commit()
    return officer


async def approved_officer(officer: Officer = Depends(identified_officer)) -> Officer:
    if officer.approval_status != "approved" or not officer.is_active:
        raise HTTPException(403, "Government workspace access requires administrator approval.")
    return officer


async def admin_officer(officer: Officer = Depends(approved_officer)) -> Officer:
    if officer.role != "admin":
        raise HTTPException(403, "Administrator access is required.")
    return officer


def officer_dict(officer: Officer) -> dict:
    return {
        "id": officer.id, "email": officer.email, "name": officer.name,
        "organization": officer.organization, "designation": officer.designation,
        "role": officer.role, "approval_status": officer.approval_status,
        "is_active": bool(officer.is_active),
    }
