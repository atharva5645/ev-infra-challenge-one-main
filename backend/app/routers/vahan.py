"""Private, project-scoped registration-flow imports and descriptive analytics."""
import hashlib
from datetime import date, datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AuditEvent, Officer, VahanDataset, VahanRegistration
from app.db.session import get_db
from app.security.auth import approved_officer
from app.security.projects import accessible_project
from app.services.vahan_analysis import active_dataset, all_datasets, analyze_dataset, dataset_dict, ensure_demo_dataset, select_dataset
from app.services.vahan_validation import MAX_UPLOAD_BYTES, validate_upload

router = APIRouter(prefix="/api/v1/projects/{project_id}/vahan", tags=["VAHAN data intelligence"])


class ActiveDatasetChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset_id: str = Field(min_length=1, max_length=100)


async def _validated_file(file: UploadFile, *, state: str, district: str | None) -> tuple[bytes, str, dict]:
    filename = Path(file.filename or "").name
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    try:
        parsed = validate_upload(filename, content, state=state, district=district)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return content, filename, parsed


@router.get("/datasets")
async def datasets(project_id: int, officer: Officer = Depends(approved_officer), db: AsyncSession = Depends(get_db)) -> dict:
    project = await accessible_project(db, project_id, officer)
    await ensure_demo_dataset(db, project)
    active = await active_dataset(db, project_id)
    versions = await all_datasets(db, project_id)
    return {"success": True, "data": [dataset_dict(item, active=bool(active and item.id == active.id)) for item in versions]}


@router.post("/preview")
async def preview(project_id: int, file: UploadFile = File(...), officer: Officer = Depends(approved_officer), db: AsyncSession = Depends(get_db)) -> dict:
    project = await accessible_project(db, project_id, officer, edit=True)
    _, filename, parsed = await _validated_file(file, state=project.state, district=project.district if project.geography_type == "district" else None)
    return {"success": True, "data": {"filename": filename, "valid": parsed["valid"], "errors": parsed["errors"],
                                     "column_mapping": parsed["column_mapping"], "preview": parsed["preview"], "quality": parsed["quality"]}}


@router.post("/import", status_code=201)
async def import_dataset(
    project_id: int, file: UploadFile = File(...),
    source_name: str = Form(...), source_type: str = Form("other"),
    extraction_date: str = Form(""), notes: str = Form(""),
    officer: Officer = Depends(approved_officer), db: AsyncSession = Depends(get_db),
) -> dict:
    project = await accessible_project(db, project_id, officer, edit=True)
    await ensure_demo_dataset(db, project)
    content, filename, parsed = await _validated_file(file, state=project.state, district=project.district if project.geography_type == "district" else None)
    if not parsed["valid"]:
        raise HTTPException(422, {"errors": parsed["errors"], "warnings": parsed["quality"]["warnings"]})
    source_name = source_name.strip()
    if not 3 <= len(source_name) <= 240:
        raise HTTPException(422, "Source name must contain 3 to 240 characters.")
    if source_type not in {"official_aggregate", "other", "synthetic"}:
        raise HTTPException(422, "Source type must be official_aggregate, other, or synthetic.")
    if any(marker in filename.casefold() for marker in ("synthetic", "demo")):
        source_type = "synthetic"
    if len(notes) > 4000:
        raise HTTPException(422, "Notes exceed 4,000 characters.")
    extracted = None
    if extraction_date.strip():
        try:
            extracted = date.fromisoformat(extraction_date.strip())
        except ValueError as exc:
            raise HTTPException(422, "Extraction date must be YYYY-MM-DD.") from exc
        if extracted > date.today():
            raise HTTPException(422, "Extraction date cannot be in the future.")
    checksum = hashlib.sha256(content).hexdigest()
    duplicate = (await db.execute(select(VahanDataset.id).where(
        VahanDataset.project_id == project_id, VahanDataset.content_sha256 == checksum,
    ))).first()
    if duplicate:
        raise HTTPException(409, "This file has already been imported into the project.")
    versions = await all_datasets(db, project_id)
    version = max((item.version_number for item in versions), default=0) + 1
    rows = parsed["rows"]
    periods = sorted({f"{row['year']:04d}-{row['month']:02d}" for row in rows})
    quality = parsed["quality"]
    quality["warnings"].append("Imported aggregate has not been independently verified against VAHAN.")
    if source_type == "synthetic":
        quality["warnings"].append("Synthetic sample counts are for demonstration only, not official VAHAN registrations.")
    dataset = VahanDataset(
        dataset_id=f"project-{project_id}-vahan-import-v{version}", project_id=project_id,
        version_number=version, source_name=source_name, source_type=source_type,
        verification_status="demo_only" if source_type == "synthetic" else "imported_unverified", data_type="registration_flow",
        state=project.state, district=project.district if project.geography_type == "district" else None,
        date_start=periods[0], date_end=periods[-1], extraction_date=extracted,
        original_filename=filename, content_sha256=checksum, notes=notes.strip() or None,
        quality_summary=quality, created_by_officer_id=officer.id,
    )
    db.add(dataset)
    await db.flush()
    db.add_all(VahanRegistration(dataset_id=dataset.id, **row) for row in rows)
    await select_dataset(db, project_id, dataset, officer.id)
    db.add(AuditEvent(actor_officer_id=officer.id, project_id=project_id, event_type="VAHAN_DATASET_IMPORTED",
                      event_metadata={"dataset_id": dataset.dataset_id, "sha256": checksum, "row_count": len(rows)}))
    await db.commit()
    await db.refresh(dataset)
    return {"success": True, "data": dataset_dict(dataset, active=True)}


@router.get("/summary")
async def summary(project_id: int, officer: Officer = Depends(approved_officer), db: AsyncSession = Depends(get_db)) -> dict:
    project = await accessible_project(db, project_id, officer)
    await ensure_demo_dataset(db, project)
    dataset = await active_dataset(db, project_id)
    if dataset is None:
        return {"success": True, "data": {"dataset": None, "dataset_status": "unavailable", "annual_registrations": [],
                                         "monthly_registrations": [], "vehicle_categories": {}, "recorded_ev_registrations": None,
                                         "current_active_ev_population": None,
                                         "current_active_ev_population_note": "Not available; no registration dataset is selected.",
                                         "data_quality": None, "methodology": "No registration dataset is available."}}
    return {"success": True, "data": await analyze_dataset(db, dataset)}


@router.get("/data-quality")
async def data_quality(project_id: int, officer: Officer = Depends(approved_officer), db: AsyncSession = Depends(get_db)) -> dict:
    project = await accessible_project(db, project_id, officer)
    await ensure_demo_dataset(db, project)
    dataset = await active_dataset(db, project_id)
    return {"success": True, "data": {"dataset": dataset_dict(dataset, active=True) if dataset else None,
                                     "quality": dataset.quality_summary if dataset else None}}


@router.patch("/active-dataset")
async def change_active(project_id: int, payload: ActiveDatasetChange, officer: Officer = Depends(approved_officer), db: AsyncSession = Depends(get_db)) -> dict:
    project = await accessible_project(db, project_id, officer, edit=True)
    await ensure_demo_dataset(db, project)
    dataset = (await db.execute(select(VahanDataset).where(
        VahanDataset.project_id == project_id, VahanDataset.dataset_id == payload.dataset_id,
    ))).scalar_one_or_none()
    if dataset is None:
        raise HTTPException(404, "Dataset version not found in this project.")
    await select_dataset(db, project_id, dataset, officer.id)
    db.add(AuditEvent(actor_officer_id=officer.id, project_id=project_id, event_type="VAHAN_ACTIVE_DATASET_CHANGED",
                      event_metadata={"dataset_id": dataset.dataset_id}))
    await db.commit()
    return {"success": True, "data": dataset_dict(dataset, active=True)}
