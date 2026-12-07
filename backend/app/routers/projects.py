from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (AuditEvent, Officer, Project, ProjectMember, ProjectVahanSelection, VahanDataset,
                           VahanRegistration, ProjectGisAnalysis, ProjectGisCell, ProjectGisCandidate)
from app.db.session import get_db
from app.models.projects import ProjectCreate, ProjectUpdate, project_dict
from app.security.auth import approved_officer, identified_officer, officer_dict
from app.security.projects import accessible_project
from app.services.gis_geography import available_geographies

router = APIRouter(prefix="/api/v1", tags=["private workspace"])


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
    access = "owner" if project.owner_officer_id == officer.id else "assigned"
    return {"success": True, "data": project_dict(project, access=access)}


@router.patch("/projects/{project_id}")
async def update_project(project_id: int, payload: ProjectUpdate, officer: Officer = Depends(approved_officer), db: AsyncSession = Depends(get_db)) -> dict:
    project = await accessible_project(db, project_id, officer, edit=True)
    if project.revision != payload.revision:
        raise HTTPException(409, "Project changed since it was last loaded. Reload and try again.")
    changes = payload.model_dump(exclude_unset=True, exclude={"revision"})
    if not changes:
        return {"success": True, "data": project_dict(project, access="owner" if project.owner_officer_id == officer.id else "editor")}
    for key, value in changes.items():
        setattr(project, key, value)
    if project.geography_type != "state" and not (project.district or project.geography_reference):
        raise HTTPException(422, "A district or region name is required.")
    project.revision += 1
    project.updated_at = datetime.now(timezone.utc)
    db.add(AuditEvent(actor_officer_id=officer.id, project_id=project.id, event_type="PROJECT_UPDATED", event_metadata={"fields": sorted(changes)}))
    await db.commit()
    await db.refresh(project)
    return {"success": True, "data": project_dict(project, access="owner" if project.owner_officer_id == officer.id else "editor")}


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
