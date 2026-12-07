"""Project-scoped registration-flow versioning and descriptive analysis."""
import hashlib
import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AuditEvent, Project, ProjectVahanSelection, VahanDataset, VahanRegistration
from app.services.vahan_validation import CATEGORIES, _key, district_matches, quality_summary

DEMO_FILE = Path(__file__).resolve().parent.parent / "data" / "vahan_registrations.json"


def dataset_dict(dataset: VahanDataset, *, active: bool = False) -> dict:
    return {
        "id": dataset.id, "dataset_id": dataset.dataset_id, "version_number": dataset.version_number,
        "source_name": dataset.source_name, "source_type": dataset.source_type,
        "verification_status": dataset.verification_status, "data_type": dataset.data_type,
        "state": dataset.state, "district": dataset.district,
        "date_start": dataset.date_start, "date_end": dataset.date_end,
        "extraction_date": dataset.extraction_date.isoformat() if dataset.extraction_date else None,
        "original_filename": dataset.original_filename, "content_sha256": dataset.content_sha256,
        "notes": dataset.notes, "quality_summary": dataset.quality_summary,
        "created_at": dataset.created_at.isoformat(), "active": active,
        "status_badge": "Synthetic" if dataset.source_type == "synthetic" else "Verified" if dataset.verification_status == "verified" else "Imported",
    }


async def all_datasets(db: AsyncSession, project_id: int) -> list[VahanDataset]:
    return list((await db.execute(select(VahanDataset).where(VahanDataset.project_id == project_id).order_by(VahanDataset.version_number))).scalars().all())


async def active_dataset(db: AsyncSession, project_id: int) -> VahanDataset | None:
    return (await db.execute(select(VahanDataset).join(
        ProjectVahanSelection, ProjectVahanSelection.dataset_id == VahanDataset.id,
    ).where(ProjectVahanSelection.project_id == project_id))).scalar_one_or_none()


async def select_dataset(db: AsyncSession, project_id: int, dataset: VahanDataset, officer_id: int) -> None:
    selection = await db.get(ProjectVahanSelection, project_id)
    if selection is None:
        db.add(ProjectVahanSelection(project_id=project_id, dataset_id=dataset.id, selected_by_officer_id=officer_id))
    else:
        selection.dataset_id = dataset.id
        selection.selected_by_officer_id = officer_id
        selection.selected_at = datetime.now(timezone.utc)


async def ensure_demo_dataset(db: AsyncSession, project: Project) -> None:
    existing = (await db.execute(select(VahanDataset.id).where(
        VahanDataset.project_id == project.id, VahanDataset.source_type == "synthetic",
    ))).first()
    if existing or project.geography_type not in {"state", "district"} or not DEMO_FILE.exists():
        return
    source = json.loads(DEMO_FILE.read_text(encoding="utf-8"))
    if source.get("is_synthetic") is not True:
        return
    selected = [record for record in source.get("records", [])
                if str(record.get("state_name", "")).casefold() == project.state.casefold()
                and (project.geography_type == "state" or district_matches(str(record.get("district_name", "")), project.district or "", project.state))]
    if not selected:
        return
    rows = []
    for record in selected:
        year, month = map(int, record["reporting_period"].split("-")[:2])
        original = record["vehicle_class"]
        rows.append({
            "state": record["state_name"], "district": record["district_name"], "rto": None,
            "year": year, "month": month,
            "vehicle_category": CATEGORIES.get(_key(original), "Other"),
            "original_vehicle_category": original, "fuel_type": "Electric",
            "original_fuel_type": "EV category in synthetic source; fuel field absent",
            "registration_count": record["ev_count"],
            "category_unknown": int(_key(original) not in CATEGORIES),
        })
    periods = sorted({f"{row['year']:04d}-{row['month']:02d}" for row in rows})
    versions = await all_datasets(db, project.id)
    version = max((item.version_number for item in versions), default=0) + 1
    quality = quality_summary(rows, extra_warnings=[
        "Synthetic demonstration values; not an official VAHAN export or verified active fleet.",
        "Synthetic source has no RTO or fuel-type field; EV context is inferred only from its stated purpose.",
    ])
    dataset = VahanDataset(
        dataset_id=f"project-{project.id}-vahan-demo-v{version}", project_id=project.id,
        version_number=version, source_name=source.get("title", "VAHAN-style synthetic demonstration dataset"),
        source_type="synthetic", verification_status="demo_only", data_type="registration_flow",
        state=project.state, district=project.district if project.geography_type == "district" else None,
        date_start=periods[0], date_end=periods[-1], extraction_date=None,
        original_filename=DEMO_FILE.name,
        content_sha256=hashlib.sha256(json.dumps(selected, sort_keys=True).encode()).hexdigest(),
        notes=source.get("disclaimer"), quality_summary=quality,
        created_by_officer_id=project.owner_officer_id,
    )
    db.add(dataset)
    await db.flush()
    db.add_all(VahanRegistration(dataset_id=dataset.id, **row) for row in rows)
    if await active_dataset(db, project.id) is None:
        await select_dataset(db, project.id, dataset, project.owner_officer_id)
    await db.commit()


async def analyze_dataset(db: AsyncSession, dataset: VahanDataset) -> dict:
    rows = (await db.execute(select(VahanRegistration).where(VahanRegistration.dataset_id == dataset.id))).scalars().all()
    monthly: dict[tuple[int, int], int] = defaultdict(int)
    category: dict[str, int] = defaultdict(int)
    annual: dict[int, int] = defaultdict(int)
    for row in rows:
        monthly[(row.year, row.month)] += row.registration_count
        category[row.vehicle_category] += row.registration_count
        annual[row.year] += row.registration_count
    monthly_result = [{"year": year, "month": month, "registrations": total}
                      for (year, month), total in sorted(monthly.items())]
    annual_result = []
    for year, total in sorted(annual.items()):
        months = sum(1 for y, _ in monthly if y == year)
        previous = annual.get(year - 1)
        previous_months = sum(1 for y, _ in monthly if y == year - 1)
        growth = round((total - previous) / previous * 100, 2) if previous and months == 12 and previous_months == 12 else None
        annual_result.append({"year": year, "registrations": total, "months_recorded": months,
                              "complete_year": months == 12, "growth_rate_pct": growth})
    return {
        "dataset": dataset_dict(dataset, active=True), "dataset_status": dataset.source_type,
        "annual_registrations": annual_result, "monthly_registrations": monthly_result,
        "vehicle_categories": dict(sorted(category.items())),
        "recorded_ev_registrations": sum(annual.values()),
        "current_active_ev_population": None,
        "current_active_ev_population_note": "Not available from registration-flow data. Registrations are activity, not verified active stock.",
        "data_quality": dataset.quality_summary,
        "methodology": "Registration counts are summed within each month and category. Annual growth is calculated only between consecutive complete calendar years with a nonzero prior total. No active-stock estimate is made.",
    }
