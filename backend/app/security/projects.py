from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Officer, Project, ProjectMember


async def accessible_project(db: AsyncSession, project_id: int, officer: Officer, *, edit: bool = False) -> Project:
    project = await db.get(Project, project_id)
    if project is None:
        raise HTTPException(404, "Project not found.")
    if project.owner_officer_id == officer.id:
        return project
    membership = (await db.execute(select(ProjectMember).where(
        ProjectMember.project_id == project_id, ProjectMember.officer_id == officer.id,
    ))).scalar_one_or_none()
    if membership is None or (edit and membership.project_role != "editor"):
        raise HTTPException(404, "Project not found.")
    return project
