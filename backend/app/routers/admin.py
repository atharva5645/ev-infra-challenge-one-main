from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AuditEvent, Officer, Project, ProjectMember
from app.db.session import get_db
from app.security.auth import admin_officer, officer_dict

router = APIRouter(prefix="/api/v1/admin", tags=["administration"])


class ApprovalChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approval_status: Literal["approved", "rejected", "suspended", "pending"]
    role: Literal["planning_officer", "reviewer"] | None = None


class MemberAdd(BaseModel):
    model_config = ConfigDict(extra="forbid")
    officer_id: int
    project_role: Literal["viewer", "editor"] = "viewer"


@router.get("/officers")
async def officers(admin: Officer = Depends(admin_officer), db: AsyncSession = Depends(get_db)) -> dict:
    rows = (await db.execute(select(Officer).order_by(Officer.created_at.desc()))).scalars().all()
    return {"success": True, "data": [officer_dict(row) for row in rows]}


@router.patch("/officers/{officer_id}/approval")
async def change_approval(officer_id: int, payload: ApprovalChange, admin: Officer = Depends(admin_officer), db: AsyncSession = Depends(get_db)) -> dict:
    officer = await db.get(Officer, officer_id)
    if officer is None:
        raise HTTPException(404, "Officer not found.")
    if officer.role == "admin" or officer.id == admin.id:
        raise HTTPException(403, "Administrator accounts must be managed out of band.")
    officer.approval_status = payload.approval_status
    officer.is_active = 0 if payload.approval_status == "suspended" else 1
    if payload.role is not None:
        officer.role = payload.role
    officer.approved_by = admin.id if payload.approval_status == "approved" else officer.approved_by
    officer.approved_at = datetime.now(timezone.utc) if payload.approval_status == "approved" else officer.approved_at
    officer.updated_at = datetime.now(timezone.utc)
    db.add(AuditEvent(actor_officer_id=admin.id, event_type="OFFICER_APPROVED" if payload.approval_status == "approved" else "OFFICER_SUSPENDED" if payload.approval_status == "suspended" else "OFFICER_APPROVAL_CHANGED", event_metadata={"officer_id": officer.id, "status": payload.approval_status}))
    await db.commit()
    return {"success": True, "data": officer_dict(officer)}


@router.post("/projects/{project_id}/members", status_code=201)
async def add_member(project_id: int, payload: MemberAdd, admin: Officer = Depends(admin_officer), db: AsyncSession = Depends(get_db)) -> dict:
    project = await db.get(Project, project_id)
    officer = await db.get(Officer, payload.officer_id)
    if project is None or officer is None or officer.approval_status != "approved" or not officer.is_active:
        raise HTTPException(404, "Project or approved officer not found.")
    if project.owner_officer_id == officer.id:
        raise HTTPException(409, "The project owner already has access.")
    existing = (await db.execute(select(ProjectMember).where(ProjectMember.project_id == project_id, ProjectMember.officer_id == officer.id))).scalar_one_or_none()
    if existing:
        raise HTTPException(409, "Officer is already assigned.")
    db.add(ProjectMember(project_id=project_id, officer_id=officer.id, project_role=payload.project_role, assigned_by=admin.id))
    db.add(AuditEvent(actor_officer_id=admin.id, project_id=project_id, event_type="PROJECT_MEMBER_ADDED", event_metadata={"officer_id": officer.id, "project_role": payload.project_role}))
    await db.commit()
    return {"success": True, "data": {"project_id": project_id, "officer_id": officer.id, "project_role": payload.project_role}}


@router.delete("/projects/{project_id}/members/{officer_id}")
async def remove_member(project_id: int, officer_id: int, admin: Officer = Depends(admin_officer), db: AsyncSession = Depends(get_db)) -> dict:
    membership = (await db.execute(select(ProjectMember).where(ProjectMember.project_id == project_id, ProjectMember.officer_id == officer_id))).scalar_one_or_none()
    if membership is None:
        raise HTTPException(404, "Project assignment not found.")
    await db.delete(membership)
    db.add(AuditEvent(actor_officer_id=admin.id, project_id=project_id, event_type="PROJECT_MEMBER_REMOVED", event_metadata={"officer_id": officer_id}))
    await db.commit()
    return {"success": True}
