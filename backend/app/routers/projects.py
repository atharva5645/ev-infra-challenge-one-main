from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from typing import Literal
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (AuditEvent, Officer, Project, ProjectMember, ProjectVahanSelection, VahanDataset,
                           VahanRegistration, ProjectGisAnalysis, ProjectGisCell, ProjectGisCandidate)
from app.db.session import get_db
from app.models.projects import ProjectCreate, ProjectSettingsUpdate, ProjectUpdate, project_dict
from app.security.auth import approved_officer, identified_officer, officer_dict
from app.security.projects import accessible_project
from app.services.gis_geography import available_geographies

router = APIRouter(prefix="/api/v1", tags=["private workspace"])


class ProjectMemberInvite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=5, max_length=320)
    project_role: Literal["viewer", "editor"] = "viewer"


class ProjectMemberRole(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project_role: Literal["viewer", "editor"]


async def owner_project(db: AsyncSession, project_id: int, officer: Officer) -> Project:
    project = await accessible_project(db, project_id, officer)
    if project.owner_officer_id != officer.id:
        raise HTTPException(404, "Project not found.")
    return project


def member_dict(member: ProjectMember, officer: Officer) -> dict:
    return {"officer_id": officer.id, "name": officer.name, "email": officer.email,
            "project_role": member.project_role, "created_at": member.created_at.isoformat()}


@router.get("/gis/geographies")
async def gis_geographies(officer: Officer = Depends(approved_officer)) -> dict:
    return {"success": True, "data": available_geographies()}


@router.get("/me")
async def me(officer: Officer = Depends(identified_officer)) -> dict:
    return {"success": True, "data": officer_dict(officer)}


@router.get("/projects")
async def list_projects(officer: Officer = Depends(approved_officer), db: AsyncSession = Depends(get_db)) -> dict:
    rows = (await db.execute(
        select(Project, ProjectMember.project_role).outerjoin(
            ProjectMember,
            (ProjectMember.project_id == Project.id) & (ProjectMember.officer_id == officer.id),
        ).where(or_(Project.owner_officer_id == officer.id, ProjectMember.officer_id == officer.id))
        .order_by(Project.updated_at.desc())
    )).all()
    return {"success": True, "data": [project_dict(p, access="owner" if p.owner_officer_id == officer.id else role) for p, role in rows]}


@router.post("/projects", status_code=201)
async def create_project(payload: ProjectCreate, officer: Officer = Depends(approved_officer), db: AsyncSession = Depends(get_db)) -> dict:
    project = Project(
        **payload.model_dump(), project_code=f"EV-{uuid4().hex[:12].upper()}",
        owner_officer_id=officer.id, status="planning", revision=1,
    )
    db.add(project)
    await db.flush()
    db.add(AuditEvent(actor_officer_id=officer.id, project_id=project.id, event_type="PROJECT_CREATED", event_metadata={"project_code": project.project_code}))
    await db.commit()
    await db.refresh(project)
    return {"success": True, "data": project_dict(project, access="owner")}


@router.get("/projects/{project_id}")
async def get_project(project_id: int, officer: Officer = Depends(approved_officer), db: AsyncSession = Depends(get_db)) -> dict:
    project = await accessible_project(db, project_id, officer)
    access = "owner" if project.owner_officer_id == officer.id else (await db.execute(select(ProjectMember.project_role).where(
        ProjectMember.project_id == project_id, ProjectMember.officer_id == officer.id))).scalar_one()
    return {"success": True, "data": project_dict(project, access=access)}


@router.patch("/projects/{project_id}")
async def update_project(project_id: int, payload: ProjectUpdate, officer: Officer = Depends(approved_officer), db: AsyncSession = Depends(get_db)) -> dict:
    project = await accessible_project(db, project_id, officer, edit=True)
    if project.revision != payload.revision:
        raise HTTPException(409, "Project changed since it was last loaded. Reload and try again.")
    changes = payload.model_dump(exclude_unset=True, exclude={"revision"})
    if not changes:
        return {"success": True, "data": project_dict(project, access="owner" if project.owner_officer_id == officer.id else "editor")}
    previous_type, previous_state = project.geography_type, project.state
    for key, value in changes.items():
        setattr(project, key, value)
    if project.geography_type != previous_type or project.state != previous_state:
        project.planning_boundary_geojson = None
    if project.geography_type == "state" and project.settings:
        settings = dict(project.settings)
        settings["analysis"] = {**settings.get("analysis", {}), "resolution": 5}
        project.settings = settings
    if project.geography_type != "state" and not (project.district or project.geography_reference):
        raise HTTPException(422, "A district or region name is required.")
    project.revision += 1
    project.updated_at = datetime.now(timezone.utc)
    db.add(AuditEvent(actor_officer_id=officer.id, project_id=project.id, event_type="PROJECT_UPDATED", event_metadata={"fields": sorted(changes)}))
    await db.commit()
    await db.refresh(project)
    return {"success": True, "data": project_dict(project, access="owner" if project.owner_officer_id == officer.id else "editor")}


@router.patch("/projects/{project_id}/settings")
async def update_project_settings(project_id: int, payload: ProjectSettingsUpdate,
                                  officer: Officer = Depends(approved_officer), db: AsyncSession = Depends(get_db)) -> dict:
    project = await accessible_project(db, project_id, officer, edit=True)
    if project.revision != payload.revision:
        raise HTTPException(409, "Project changed since it was last loaded. Reload and try again.")
    if project.geography_type == "state" and payload.settings.analysis.resolution != 5:
        raise HTTPException(422, "State analysis uses H3 resolution 5.")
    project.settings = payload.settings.model_dump()
    project.revision += 1
    project.updated_at = datetime.now(timezone.utc)
    db.add(AuditEvent(actor_officer_id=officer.id, project_id=project.id,
                      event_type="PROJECT_SETTINGS_UPDATED", event_metadata={"revision": project.revision}))
    await db.commit()
    await db.refresh(project)
    return {"success": True, "data": project_dict(project, access="owner" if project.owner_officer_id == officer.id else "editor")}


@router.get("/projects/{project_id}/members")
async def list_project_members(project_id: int, officer: Officer = Depends(approved_officer),
                               db: AsyncSession = Depends(get_db)) -> dict:
    await owner_project(db, project_id, officer)
    rows = (await db.execute(select(ProjectMember, Officer).join(Officer, ProjectMember.officer_id == Officer.id)
                             .where(ProjectMember.project_id == project_id).order_by(Officer.name))).all()
    return {"success": True, "data": [member_dict(member, person) for member, person in rows]}


@router.post("/projects/{project_id}/members", status_code=201)
async def invite_project_member(project_id: int, payload: ProjectMemberInvite,
                                officer: Officer = Depends(approved_officer), db: AsyncSession = Depends(get_db)) -> dict:
    project = await owner_project(db, project_id, officer)
    email = payload.email.strip().lower()
    if "@" not in email:
        raise HTTPException(422, "Enter a valid officer email address.")
    person = (await db.execute(select(Officer).where(func.lower(Officer.email) == email))).scalar_one_or_none()
    if person is None or person.approval_status != "approved" or not person.is_active or person.id == project.owner_officer_id:
        raise HTTPException(404, "Approved officer not found. Ask an administrator to approve the account first.")
    existing = (await db.execute(select(ProjectMember).where(
        ProjectMember.project_id == project_id, ProjectMember.officer_id == person.id))).scalar_one_or_none()
    if existing:
        raise HTTPException(409, "Officer already has access to this project.")
    member = ProjectMember(project_id=project_id, officer_id=person.id, project_role=payload.project_role, assigned_by=officer.id)
    db.add(member)
    db.add(AuditEvent(actor_officer_id=officer.id, project_id=project_id, event_type="PROJECT_MEMBER_ADDED",
                      event_metadata={"officer_id": person.id, "project_role": payload.project_role}))
    await db.commit()
    await db.refresh(member)
    return {"success": True, "data": member_dict(member, person)}


@router.patch("/projects/{project_id}/members/{officer_id}")
async def change_project_member_role(project_id: int, officer_id: int, payload: ProjectMemberRole,
                                     officer: Officer = Depends(approved_officer), db: AsyncSession = Depends(get_db)) -> dict:
    await owner_project(db, project_id, officer)
    member = (await db.execute(select(ProjectMember).where(
        ProjectMember.project_id == project_id, ProjectMember.officer_id == officer_id))).scalar_one_or_none()
    if member is None:
        raise HTTPException(404, "Project member not found.")
    member.project_role = payload.project_role
    db.add(AuditEvent(actor_officer_id=officer.id, project_id=project_id, event_type="PROJECT_MEMBER_ROLE_UPDATED",
                      event_metadata={"officer_id": officer_id, "project_role": payload.project_role}))
    await db.commit()
    person = await db.get(Officer, officer_id)
    return {"success": True, "data": member_dict(member, person)}


@router.delete("/projects/{project_id}/members/{officer_id}")
async def revoke_project_member(project_id: int, officer_id: int, officer: Officer = Depends(approved_officer),
                                db: AsyncSession = Depends(get_db)) -> dict:
    await owner_project(db, project_id, officer)
    member = (await db.execute(select(ProjectMember).where(
        ProjectMember.project_id == project_id, ProjectMember.officer_id == officer_id))).scalar_one_or_none()
    if member is None:
        raise HTTPException(404, "Project member not found.")
    await db.delete(member)
    db.add(AuditEvent(actor_officer_id=officer.id, project_id=project_id, event_type="PROJECT_MEMBER_REMOVED",
                      event_metadata={"officer_id": officer_id}))
    await db.commit()
    return {"success": True, "data": {"officer_id": officer_id}}


@router.delete("/projects/{project_id}")
async def delete_project(project_id: int, officer: Officer = Depends(approved_officer), db: AsyncSession = Depends(get_db)) -> dict:
    project = await accessible_project(db, project_id, officer)
    if project.owner_officer_id != officer.id:
        raise HTTPException(404, "Project not found.")

    dataset_ids = select(VahanDataset.id).where(VahanDataset.project_id == project_id)
    analysis_ids = select(ProjectGisAnalysis.id).where(ProjectGisAnalysis.project_id == project_id)
    await db.execute(delete(ProjectGisCandidate).where(ProjectGisCandidate.project_id == project_id))
    await db.execute(delete(ProjectGisCell).where(ProjectGisCell.analysis_id.in_(analysis_ids)))
    await db.execute(delete(ProjectGisAnalysis).where(ProjectGisAnalysis.project_id == project_id))
    await db.execute(delete(ProjectVahanSelection).where(ProjectVahanSelection.project_id == project_id))
    await db.execute(delete(VahanRegistration).where(VahanRegistration.dataset_id.in_(dataset_ids)))
    await db.execute(delete(VahanDataset).where(VahanDataset.project_id == project_id))
    await db.execute(delete(ProjectMember).where(ProjectMember.project_id == project_id))
    # Retain the event trail without a foreign key to the removed project.
    await db.execute(update(AuditEvent).where(AuditEvent.project_id == project_id).values(project_id=None))
    db.add(AuditEvent(actor_officer_id=officer.id, project_id=None, event_type="PROJECT_DELETED",
                      event_metadata={"project_id": project_id, "project_code": project.project_code}))
    await db.delete(project)
    await db.commit()
    return {"success": True, "data": {"id": project_id}}
