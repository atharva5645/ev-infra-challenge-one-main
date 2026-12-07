"""Out-of-band initial admin setup after Firebase identity verification.

Run from backend/: python -m scripts.bootstrap_admin <firebase-uid>
Requires Firebase Admin credentials on the host. Never expose this as an HTTP route.
"""
import asyncio
import sys
from datetime import datetime, timezone

from firebase_admin import auth
from sqlalchemy import select

from app.db.models import AuditEvent, Officer
from app.db.session import AsyncSessionLocal
from app.security.auth import initialize_firebase
from migrations.phase1_private_workspace import migrate


async def bootstrap(uid: str) -> None:
    initialize_firebase()
    user = auth.get_user(uid)
    if not user.email or not user.email_verified or user.disabled:
        raise ValueError("Firebase user must have a verified email and active account.")
    await migrate()
    async with AsyncSessionLocal() as db:
        officer = (await db.execute(select(Officer).where(Officer.firebase_uid == uid))).scalar_one_or_none()
        if officer is None:
            officer = Officer(firebase_uid=uid, email=user.email, name=user.display_name or user.email)
            db.add(officer)
            await db.flush()
        officer.role = "admin"
        officer.approval_status = "approved"
        officer.is_active = 1
        officer.approved_at = datetime.now(timezone.utc)
        officer.updated_at = datetime.now(timezone.utc)
        db.add(AuditEvent(actor_officer_id=officer.id, event_type="OFFICER_APPROVED", event_metadata={"bootstrap": True}))
        await db.commit()
        print(f"Bootstrapped administrator officer ID {officer.id}.")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python -m scripts.bootstrap_admin <firebase-uid>")
    asyncio.run(bootstrap(sys.argv[1]))
