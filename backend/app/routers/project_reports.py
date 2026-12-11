"""Protected, versioned planning report API."""
from __future__ import annotations

import copy
import json
import os
from datetime import datetime, timezone
from hashlib import sha256

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.db.models import AuditEvent, Officer, PlanningReport
from app.db.session import get_db
from app.security.auth import approved_officer
from app.security.projects import accessible_project
from app.services.planning_reports import build_context, build_preview_context, render_pdf

router = APIRouter(prefix="/api/v1/projects/{project_id}/reports", tags=["project reports"])


class Remarks(BaseModel):
    model_config = ConfigDict(extra="forbid")
    observations: str = Field(default="", max_length=1500)
    implementation_notes: str = Field(default="", max_length=1500)
    administrative_remarks: str = Field(default="", max_length=1500)


class ReportEdits(BaseModel):
    """Officer-authored narrative; sourced figures and site coordinates stay read-only."""
    model_config = ConfigDict(extra="forbid")
    executive_summary: str = Field(default="", max_length=500)
    registration_analysis: str = Field(default="", max_length=500)
    location_notes: str = Field(default="", max_length=500)
    budget_notes: str = Field(default="", max_length=500)
    recommendations: str = Field(default="", max_length=500)


class ReportInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario_id: int = Field(ge=1)
    gis_version: int = Field(ge=1)
    remarks: Remarks = Field(default_factory=Remarks)
    edits: ReportEdits = Field(default_factory=ReportEdits)
    reviewed_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")


class PreviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario_id: int | None = Field(default=None, ge=1)
    gis_version: int | None = Field(default=None, ge=1)
    remarks: Remarks = Field(default_factory=Remarks)
    edits: ReportEdits = Field(default_factory=ReportEdits)


def metadata(row: PlanningReport) -> dict:
    return {"id": row.id, "report_id": row.report_code, "report_version": row.version_number,
            "project_id": row.project_id, "project_revision": row.project_revision,
            "vahan_dataset_id": row.vahan_dataset_id, "vahan_dataset_version": row.vahan_dataset_version,
            "gis_analysis_id": row.gis_analysis_id, "gis_analysis_version": row.gis_analysis_version,
            "budget_scenario_id": row.budget_scenario_id, "cost_assumption_version": row.cost_assumption_version,
            "generated_at": row.generated_at.isoformat(), "generated_by": row.snapshot["officer"]["name"],
            "status": row.status, "pdf_sha256": row.pdf_sha256}


def preview_data(context: dict | None, missing: list[str]) -> dict:
    if context is None:
        return {"ready": False, "missing": missing, "report": None}
    return {"ready": not missing, "missing": missing, "report": {key: value for key, value in context.items()
            if key not in {"charts", "maps"}}}


def report_fingerprint(context: dict) -> str:
    """Identify the exact sourced data and officer wording shown in a preview."""
    reviewed = {key: value for key, value in context.items() if key != "meta"}
    return sha256(json.dumps(reviewed, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


async def next_version(db: AsyncSession, project_id: int) -> int:
    return ((await db.execute(select(func.max(PlanningReport.version_number)).where(
        PlanningReport.project_id == project_id))).scalar() or 0) + 1


async def report_or_404(db: AsyncSession, project_id: int, report_id: int) -> PlanningReport:
    row = (await db.execute(select(PlanningReport).where(PlanningReport.id == report_id,
            PlanningReport.project_id == project_id))).scalar_one_or_none()
    if row is None:
        raise HTTPException(404, "Report version not found in this project.")
    return row


@router.get("/preview")
async def preview(project_id: int, scenario_id: int | None = Query(default=None, ge=1),
                  gis_version: int | None = Query(default=None, ge=1),
                  officer: Officer = Depends(approved_officer), db: AsyncSession = Depends(get_db)):
    project = await accessible_project(db, project_id, officer)
    context, missing = await build_preview_context(db, project, officer, scenario_id, gis_version)
    return {"success": True, "data": preview_data(context, missing)}


@router.post("/preview/pdf")
async def preview_pdf(project_id: int, payload: PreviewInput,
                      officer: Officer = Depends(approved_officer), db: AsyncSession = Depends(get_db)):
    """Render the same HTML template used for saved reports without creating a version."""
    project = await accessible_project(db, project_id, officer)
    context, missing = await build_preview_context(db, project, officer, payload.scenario_id,
                                                   payload.gis_version, payload.remarks.model_dump(), payload.edits.model_dump())
    context["meta"].update({"version": "PREVIEW", "status": "preview",
                             "demo": os.getenv("AUTH_MODE", "demo") == "demo"})
    try:
        pdf = await run_in_threadpool(render_pdf, context)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return Response(content=pdf, media_type="application/pdf", headers={
        "Content-Disposition": 'inline; filename="planning-report-preview.pdf"',
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
        "X-Report-Data-Fingerprint": report_fingerprint(context)})


@router.get("")
async def list_reports(project_id: int, officer: Officer = Depends(approved_officer),
                       db: AsyncSession = Depends(get_db)):
    await accessible_project(db, project_id, officer)
    rows = (await db.execute(select(PlanningReport).where(PlanningReport.project_id == project_id)
                             .order_by(PlanningReport.version_number.desc()))).scalars().all()
    return {"success": True, "data": [metadata(row) for row in rows]}


@router.post("", status_code=201)
async def generate(project_id: int, payload: ReportInput, officer: Officer = Depends(approved_officer),
                   db: AsyncSession = Depends(get_db)):
    project = await accessible_project(db, project_id, officer, edit=True)
    context, missing = await build_context(db, project, officer, payload.scenario_id, payload.gis_version,
                                           payload.remarks.model_dump(), payload.edits.model_dump())
    if missing or context is None:
        raise HTTPException(409, "Report cannot be generated yet: " + "; ".join(missing))
    if report_fingerprint(context) != payload.reviewed_fingerprint:
        raise HTTPException(409, "Saved project data or report wording changed since preview. Refresh the PDF preview before saving.")
    version = await next_version(db, project_id)
    context["meta"].update({"version": f"REPORT-V{version}", "status": "draft",
                             "demo": os.getenv("AUTH_MODE", "demo") == "demo"})
    try:
        pdf = await run_in_threadpool(render_pdf, context)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    row = PlanningReport(project_id=project_id, version_number=version, report_code=f"REPORT-V{version}",
                         project_revision=project.revision, vahan_dataset_id=context["vahan"]["dataset_id"],
                         vahan_dataset_version=context["vahan"]["version"],
                         gis_analysis_id=context["gis"]["analysis_id"], gis_analysis_version=context["gis"]["version"],
                         budget_scenario_id=payload.scenario_id, cost_assumption_version=context["budget"]["cost_assumption_version"],
                         generated_at=datetime.fromisoformat(context["meta"]["generated_at"]),
                         generated_by_officer_id=officer.id, status="draft", snapshot=context,
                         pdf_sha256=sha256(pdf).hexdigest(), pdf_bytes=pdf)
    db.add(row)
    db.add(AuditEvent(actor_officer_id=officer.id, project_id=project_id, event_type="PLANNING_REPORT_GENERATED",
                      event_metadata={"report_version": version, "gis_version": payload.gis_version,
                                      "scenario_id": payload.scenario_id}))
    await db.commit()
    await db.refresh(row)
    return {"success": True, "data": metadata(row)}


@router.get("/{report_id}")
async def get_report(project_id: int, report_id: int, officer: Officer = Depends(approved_officer),
                     db: AsyncSession = Depends(get_db)):
    await accessible_project(db, project_id, officer)
    row = await report_or_404(db, project_id, report_id)
    return {"success": True, "data": {**metadata(row), "report": preview_data(row.snapshot, [])["report"]}}


@router.get("/{report_id}/download")
async def download(project_id: int, report_id: int, officer: Officer = Depends(approved_officer),
                   db: AsyncSession = Depends(get_db)):
    await accessible_project(db, project_id, officer)
    row = await report_or_404(db, project_id, report_id)
    return Response(content=row.pdf_bytes, media_type="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="project-{project_id}-{row.report_code}.pdf"',
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


@router.post("/{report_id}/finalize", status_code=201)
async def finalize(project_id: int, report_id: int, officer: Officer = Depends(approved_officer),
                   db: AsyncSession = Depends(get_db)):
    await accessible_project(db, project_id, officer, edit=True)
    source = await report_or_404(db, project_id, report_id)
    if source.status != "draft":
        raise HTTPException(409, "Only a draft report can be finalized.")
    version = await next_version(db, project_id)
    context = copy.deepcopy(source.snapshot)
    context["meta"] = {**context["meta"], "version": f"REPORT-V{version}", "status": "final",
                       "generated_at": datetime.now(timezone.utc).isoformat()}
    context["officer"] = {**context["officer"], "name": officer.name,
                          "organization": officer.organization or "Not recorded"}
    pdf = await run_in_threadpool(render_pdf, context)
    row = PlanningReport(project_id=project_id, version_number=version, report_code=f"REPORT-V{version}",
                         project_revision=source.project_revision, vahan_dataset_id=source.vahan_dataset_id,
                         vahan_dataset_version=source.vahan_dataset_version, gis_analysis_id=source.gis_analysis_id,
                         gis_analysis_version=source.gis_analysis_version, budget_scenario_id=source.budget_scenario_id,
                         cost_assumption_version=source.cost_assumption_version,
                         generated_at=datetime.fromisoformat(context["meta"]["generated_at"]),
                         generated_by_officer_id=officer.id, status="final", snapshot=context,
                         pdf_sha256=sha256(pdf).hexdigest(), pdf_bytes=pdf)
    db.add(row)
    db.add(AuditEvent(actor_officer_id=officer.id, project_id=project_id, event_type="PLANNING_REPORT_FINALIZED",
                      event_metadata={"draft_report_id": source.id, "report_version": version}))
    await db.commit()
    await db.refresh(row)
    return {"success": True, "data": metadata(row)}


@router.post("/{report_id}/archive")
async def archive(project_id: int, report_id: int, officer: Officer = Depends(approved_officer),
                  db: AsyncSession = Depends(get_db)):
    await accessible_project(db, project_id, officer, edit=True)
    row = await report_or_404(db, project_id, report_id)
    row.status = "archived"
    db.add(AuditEvent(actor_officer_id=officer.id, project_id=project_id, event_type="PLANNING_REPORT_ARCHIVED",
                      event_metadata={"report_id": row.id}))
    await db.commit()
    return {"success": True, "data": metadata(row)}
