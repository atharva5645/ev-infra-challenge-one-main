"""Build a traceable, frozen five-page planning report from saved project records."""
from __future__ import annotations

import base64
from collections import defaultdict
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape
from PIL import Image, ImageDraw, ImageFont
from pypdf import PdfReader
from shapely.geometry import Point, shape
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from xhtml2pdf import pisa

from app.db.models import (BudgetScenario, ChargerUnified, Officer, Project, ProjectGisAnalysis,
                           ProjectGisCandidate, ProjectGisCell, VahanRegistration)
from app.services.project_gis import known_chargers
from app.services.gis_scoring import haversine_km
from app.services.vahan_analysis import active_dataset

TEMPLATE_ROOT = Path(__file__).resolve().parents[3]
TEMPLATE_NAME = "EV_INFRA_REPORT_TEMPLATE.html"
NOT_INCLUDED = "Not included - requires verification"


def money(paise: int | None) -> str:
    return NOT_INCLUDED if paise is None else f"INR {paise / 100:,.0f}"


def _png_uri(image: Image.Image) -> str:
    output = BytesIO()
    image.save(output, format="PNG")
    return "data:image/png;base64," + base64.b64encode(output.getvalue()).decode("ascii")


def _chart(rows: list[tuple[str, int]], *, width: int = 1000, height: int = 260, color: str = "#087c58") -> str:
    image = Image.new("RGB", (width, height), "#f8fbf8")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default()
    if not rows:
        draw.text((28, 112), "No saved values", fill="#61786c", font=font)
        return _png_uri(image)
    rows = rows[:10]
    maximum = max(value for _, value in rows) or 1
    slot = (height - 32) / len(rows)
    for index, (label, value) in enumerate(rows):
        y = int(14 + index * slot)
        draw.text((14, y + 5), str(label)[:22], fill="#29493b", font=font)
        x = 185
        bar = int((width - 280) * value / maximum)
        draw.rounded_rectangle((x, y + 3, x + max(bar, 2), y + min(slot - 5, 19)), radius=3, fill=color)
        draw.text((x + max(bar, 2) + 8, y + 5), f"{value:,}", fill="#29493b", font=font)
    return _png_uri(image)


def _map(boundary_geojson: dict, chargers: list[dict], sites: list[dict], cells: list[ProjectGisCell]) -> str:
    image = Image.new("RGB", (1100, 475), "#f5f9f5")
    draw = ImageDraw.Draw(image)
    geometry = shape(boundary_geojson["features"][0]["geometry"])
    min_x, min_y, max_x, max_y = geometry.bounds
    pad_x = max((max_x - min_x) * .06, .012)
    pad_y = max((max_y - min_y) * .06, .012)
    min_x -= pad_x; max_x += pad_x; min_y -= pad_y; max_y += pad_y
    def point(lon: float, lat: float) -> tuple[int, int]:
        return (int(40 + (lon - min_x) / (max_x - min_x) * 1020),
                int(20 + (max_y - lat) / (max_y - min_y) * 400))
    polygons = list(geometry.geoms) if hasattr(geometry, "geoms") else [geometry]
    for polygon in polygons:
        draw.polygon([point(x, y) for x, y in polygon.exterior.coords], fill="#e0ede1", outline="#145f4d", width=3)
        for ring in polygon.interiors:
            draw.polygon([point(x, y) for x, y in ring.coords], fill="#f5f9f5")
    for cell in cells[:150]:
        try:
            area = shape(cell.geometry)
            for polygon in (list(area.geoms) if hasattr(area, "geoms") else [area]):
                draw.polygon([point(x, y) for x, y in polygon.exterior.coords], fill="#f7c4a7", outline="#d17c5c")
        except (ValueError, KeyError, TypeError):
            continue
    for charger in chargers[:400]:
        x, y = point(charger["longitude"], charger["latitude"])
        draw.ellipse((x - 3, y - 3, x + 3, y + 3), fill="#138aaa", outline="#ffffff")
    for site in sites[:80]:
        x, y = point(site["longitude"], site["latitude"])
        draw.ellipse((x - 7, y - 7, x + 7, y + 7), fill="#087c58", outline="#ffffff", width=2)
    draw.rectangle((0, 435, 1100, 475), fill="#ffffff")
    draw.text((25, 447), "Boundary", fill="#145f4d")
    draw.text((180, 447), "Known charger (blue)", fill="#138aaa")
    draw.text((450, 447), "Funded candidate (green)", fill="#087c58")
    draw.text((780, 447), "High-gap cell (orange)", fill="#c56b4a")
    return _png_uri(image)


async def build_context(db: AsyncSession, project: Project, officer: Officer,
                        scenario_id: int | None, gis_version: int | None,
                        remarks: dict[str, str] | None = None,
                        edits: dict[str, str] | None = None) -> tuple[dict | None, list[str]]:
    """Return report data or actionable readiness failures; never fetch live OSM."""
    missing: list[str] = []
    if not all((project.name.strip(), project.state.strip(), project.objective.strip(), project.target_year, project.budget_paise > 0)):
        missing.append("Complete project name, geography, objective, target year and planning budget.")
    dataset = await active_dataset(db, project.id)
    if dataset is None:
        missing.append("Select an active VAHAN dataset.")
    analysis_query = select(ProjectGisAnalysis).where(ProjectGisAnalysis.project_id == project.id)
    if gis_version is not None:
        analysis_query = analysis_query.where(ProjectGisAnalysis.version_number == gis_version)
    analysis = (await db.execute(analysis_query.order_by(ProjectGisAnalysis.version_number.desc()).limit(1))).scalar_one_or_none()
    if analysis is None:
        missing.append("Run and save a GIS analysis for this project.")
    scenario_query = select(BudgetScenario).where(BudgetScenario.project_id == project.id)
    if scenario_id is not None:
        scenario_query = scenario_query.where(BudgetScenario.id == scenario_id)
    scenario = (await db.execute(scenario_query.order_by(BudgetScenario.id.desc()).limit(1))).scalar_one_or_none()
    if scenario is None:
        missing.append("Save a budget scenario.")
    selected = (scenario.result or {}).get("selected_sites", []) if scenario else []
    if not selected:
        missing.append("The saved budget scenario has no funded candidate sites.")
    if scenario and scenario.budget_paise > project.budget_paise:
        missing.append("Choose a scenario within the project's planning budget.")
    if scenario and (scenario.result or {}).get("total_capex_paise", 0) > scenario.budget_paise:
        missing.append("The saved scenario exceeds its budget; save a corrected scenario.")
    if missing:
        return None, missing
    assert dataset and analysis and scenario
    if analysis.vahan_dataset_id and analysis.vahan_dataset_id != dataset.dataset_id:
        missing.append("The GIS analysis used another VAHAN dataset. Select that dataset or run a new GIS analysis.")
    candidate_ids = [str(site.get("candidate_id", "")) for site in selected]
    candidates = (await db.execute(select(ProjectGisCandidate).where(
        ProjectGisCandidate.project_id == project.id, ProjectGisCandidate.analysis_id == analysis.id,
        ProjectGisCandidate.candidate_id.in_(candidate_ids)))).scalars().all()
    candidate_by_id = {candidate.candidate_id: candidate for candidate in candidates}
    if len(candidate_by_id) != len(set(candidate_ids)):
        missing.append("The scenario includes sites from a different GIS analysis. Save a matching scenario.")
    versions = {site.get("plan", {}).get("assumption_version") for site in selected if site.get("plan")}
    if len(versions) != 1 or None in versions:
        missing.append("Recalculate funded site estimates using one cost assumption version, then save a new scenario.")
    if missing:
        return None, missing
    rows = (await db.execute(select(VahanRegistration).where(VahanRegistration.dataset_id == dataset.id))).scalars().all()
    monthly: dict[str, int] = defaultdict(int)
    categories: dict[str, int] = defaultdict(int)
    for row in rows:
        monthly[f"{row.year:04d}-{row.month:02d}"] += row.registration_count
        categories[row.vehicle_category] += row.registration_count
    cells = (await db.execute(select(ProjectGisCell).where(ProjectGisCell.analysis_id == analysis.id,
                                                      ProjectGisCell.coverage_gap_score >= 70))).scalars().all()
    high_gap_near_sites = [cell for cell in cells if any(haversine_km((cell.center_lat, cell.center_lon),
                                  (site["latitude"], site["longitude"])) <= 10 for site in selected)]
    boundary = shape(analysis.boundary_geojson["features"][0]["geometry"])
    chargers = await known_chargers(db, boundary)
    charger_map_note = None
    if len(chargers) != analysis.summary.get("existing_known_chargers"):
        chargers = []
        charger_map_note = "Charger dots omitted: the current directory differs from the saved GIS count."
    sites = []
    cost_keys = ("equipment_cost_paise", "electrical_cost_paise", "civil_cost_paise",
                 "installation_cost_paise", "software_cost_paise", "contingency_cost_paise")
    totals = {key: 0 for key in cost_keys}
    land_total = 0
    land_missing = False
    for index, selected_site in enumerate(selected, 1):
        candidate = candidate_by_id[selected_site["candidate_id"]]
        plan = selected_site["plan"]
        estimate = plan["estimate"]
        for key in cost_keys:
            totals[key] += int(estimate.get(key, 0))
        if estimate.get("land_cost_paise") is None:
            land_missing = True
        else:
            land_total += int(estimate["land_cost_paise"])
        sites.append({"rank": index, "id": candidate.candidate_id, "name": candidate.name,
                      "latitude": candidate.latitude, "longitude": candidate.longitude,
                      "score": round(candidate.suitability_score, 1),
                      "nearest_km": candidate.nearest_charger_distance_km,
                      "configuration": ", ".join(f"{line['quantity']} x {line['type'].replace('_', ' ')}" for line in plan["chargers"]),
                      "capex": money(estimate["total_capex_paise"]), "status": "Funded in scenario",
                      "reasons": list(candidate.reasons or [])[:3],
                      "verification": list(candidate.pending_verification or [])[:3],
                      "benefit": round(float(selected_site.get("portfolio_benefit", 0)), 2)})
    budget_result = scenario.result
    context = {
        "project": {"id": project.id, "code": project.project_code, "name": project.name,
                    "region": ", ".join(filter(None, [project.district, project.state])),
                    "geography_type": project.geography_type, "objective": project.objective,
                    "target_year": project.target_year, "budget": money(project.budget_paise),
                    "revision": project.revision, "status": project.status},
        "vahan": {"dataset_id": dataset.dataset_id, "version": dataset.version_number,
                  "status": "Synthetic demo dataset" if dataset.source_type == "synthetic" else
                            "Imported - unverified" if dataset.verification_status != "verified" else "Verified source",
                  "source": dataset.source_name, "date_range": f"{dataset.date_start} to {dataset.date_end}",
                  "registrations": sum(monthly.values()), "categories": dict(categories),
                  "monthly": [{"period": k, "count": v} for k, v in sorted(monthly.items())]},
        "gis": {"analysis_id": analysis.analysis_id, "version": analysis.version_number,
                "known_chargers": analysis.summary.get("existing_known_chargers", 0),
                "high_gap_cells": analysis.summary.get("high_priority_cells", 0),
                "gap_cells": analysis.summary.get("gap_cells", 0),
                "charger_snapshot_date": analysis.charger_snapshot_date,
                "boundary_source": analysis.boundary_source_version,
                "algorithm_version": analysis.algorithm_version,
                "map_note": charger_map_note},
        "candidates": sites,
        "budget": {"scenario_id": scenario.id, "scenario_name": scenario.name,
                   "scenario_budget": money(scenario.budget_paise),
                   "funded_count": len(sites), "capex": money(budget_result["total_capex_paise"]),
                   "annual_opex": money(budget_result["annual_opex_paise"]),
                   "remaining": money(budget_result["budget_remaining_paise"]),
                   "cost_assumption_version": next(iter(versions)),
                   "breakdown": [{"name": label, "value": money(totals[key])} for key, label in (
                       ("equipment_cost_paise", "Equipment"), ("electrical_cost_paise", "Electrical"),
                       ("civil_cost_paise", "Civil"), ("installation_cost_paise", "Installation"),
                       ("software_cost_paise", "Software / connectivity"),
                       ("contingency_cost_paise", "Contingency"))] +
                       [{"name": "Land / lease", "value": NOT_INCLUDED if land_missing else money(land_total)}]},
        "impact": {"high_gap_baseline": len(cells), "high_gap_near_funded": len(high_gap_near_sites),
                   "portfolio_benefit": budget_result.get("portfolio_benefit"),
                   "method": "High-gap cell centres within 10 km straight-line of a funded candidate; not measured service coverage."},
        "sources": [f"VAHAN: {dataset.source_name} ({dataset.dataset_id})",
                    f"Chargers: BEE directory snapshot {analysis.charger_snapshot_date}",
                    f"GIS boundary: {analysis.boundary_source_version}; algorithm {analysis.algorithm_version}",
                    f"Budget: scenario {scenario.id}; cost assumptions v{next(iter(versions))}"],
        "limitations": ["Registration flows do not establish active EV population.",
                        "Directory charger operation and site land, grid and access need field verification.",
                        "Candidate scores and budget costs are planning estimates, not approvals or quotations."],
        "officer": {"name": officer.name, "organization": officer.organization or "Not recorded",
                    "remarks": remarks or {"observations": "", "implementation_notes": "", "administrative_remarks": ""}},
        "editorial": {key: str((edits or {}).get(key, "")).strip() for key in (
            "executive_summary", "registration_analysis", "location_notes", "budget_notes", "recommendations")},
        "meta": {"generated_at": datetime.now(timezone.utc).isoformat(), "status": "draft", "version": None,
                 "demo": True},
    }
    context["charts"] = {
        "registrations": _chart([(item["period"], item["count"]) for item in context["vahan"]["monthly"][-10:]]),
        "categories": _chart(sorted(categories.items(), key=lambda pair: -pair[1])[:6], color="#138aaa"),
        "budget": _chart([(item["name"], totals[key] // 100) for key, item in zip(cost_keys, context["budget"]["breakdown"])], color="#087c58"),
        "impact": _chart([("High-gap cells", len(cells)), ("Within 10 km of selected sites", len(high_gap_near_sites))], color="#c76c48"),
    }
    context["maps"] = {"sites": _map(analysis.boundary_geojson, chargers, sites, high_gap_near_sites)}
    return context, []


async def build_preview_context(db: AsyncSession, project: Project, officer: Officer,
                                scenario_id: int | None, gis_version: int | None,
                                remarks: dict[str, str] | None = None,
                                edits: dict[str, str] | None = None) -> tuple[dict, list[str]]:
    """Show every saved input in the template, marking missing parts without saving a report."""
    complete, missing = await build_context(db, project, officer, scenario_id, gis_version, remarks, edits)
    if complete is not None:
        return complete, []

    dataset = await active_dataset(db, project.id)
    analysis_query = select(ProjectGisAnalysis).where(ProjectGisAnalysis.project_id == project.id)
    if gis_version is not None:
        analysis_query = analysis_query.where(ProjectGisAnalysis.version_number == gis_version)
    analysis = (await db.execute(analysis_query.order_by(ProjectGisAnalysis.version_number.desc()).limit(1))).scalar_one_or_none()
    scenario_query = select(BudgetScenario).where(BudgetScenario.project_id == project.id)
    if scenario_id is not None:
        scenario_query = scenario_query.where(BudgetScenario.id == scenario_id)
    scenario = (await db.execute(scenario_query.order_by(BudgetScenario.id.desc()).limit(1))).scalar_one_or_none()
    registrations = (await db.execute(select(VahanRegistration).where(
        VahanRegistration.dataset_id == dataset.id))).scalars().all() if dataset else []
    monthly: dict[str, int] = defaultdict(int)
    categories: dict[str, int] = defaultdict(int)
    for row in registrations:
        monthly[f"{row.year:04d}-{row.month:02d}"] += row.registration_count
        categories[row.vehicle_category] += row.registration_count

    result = scenario.result or {} if scenario else {}
    selected = result.get("selected_sites", [])
    candidate_ids = [str(item.get("candidate_id", "")) for item in selected]
    candidates = (await db.execute(select(ProjectGisCandidate).where(
        ProjectGisCandidate.project_id == project.id,
        ProjectGisCandidate.analysis_id == analysis.id,
        ProjectGisCandidate.candidate_id.in_(candidate_ids)))).scalars().all() if analysis and candidate_ids else []
    by_id = {item.candidate_id: item for item in candidates}
    sites = []
    cost_keys = ("equipment_cost_paise", "electrical_cost_paise", "civil_cost_paise",
                 "installation_cost_paise", "software_cost_paise", "contingency_cost_paise")
    totals = {key: 0 for key in cost_keys}
    for item in selected:
        candidate = by_id.get(str(item.get("candidate_id", "")))
        plan = item.get("plan") or {}
        estimate = plan.get("estimate") or {}
        if not candidate or not estimate:
            continue
        for key in cost_keys:
            totals[key] += int(estimate.get(key) or 0)
        sites.append({"id": candidate.candidate_id, "name": candidate.name,
                      "latitude": candidate.latitude, "longitude": candidate.longitude,
                      "score": round(candidate.suitability_score, 1),
                      "nearest_km": candidate.nearest_charger_distance_km,
                      "configuration": ", ".join(f"{line.get('quantity', 0)} x {str(line.get('type', '')).replace('_', ' ')}" for line in plan.get("chargers", [])) or "Not configured",
                      "capex": money(estimate.get("total_capex_paise")), "status": "Selected in scenario",
                      "reasons": list(candidate.reasons or [])[:3],
                      "verification": list(candidate.pending_verification or [])[:3]})
    cells = (await db.execute(select(ProjectGisCell).where(
        ProjectGisCell.analysis_id == analysis.id,
        ProjectGisCell.coverage_gap_score >= 70))).scalars().all() if analysis else []
    near_cells = [cell for cell in cells if any(haversine_km(
        (cell.center_lat, cell.center_lon), (site["latitude"], site["longitude"])) <= 10 for site in sites)]
    map_image = _chart([], width=1100, height=475)
    if analysis and analysis.boundary_geojson:
        try:
            boundary = shape(analysis.boundary_geojson["features"][0]["geometry"])
            chargers = await known_chargers(db, boundary)
            map_image = _map(analysis.boundary_geojson, chargers, sites, near_cells)
        except (ValueError, KeyError, TypeError, IndexError):
            pass

    context = {
        "project": {"id": project.id, "code": project.project_code, "name": project.name,
                    "region": ", ".join(filter(None, [project.district, project.state])),
                    "geography_type": project.geography_type, "objective": project.objective,
                    "target_year": project.target_year, "budget": money(project.budget_paise),
                    "revision": project.revision, "status": project.status},
        "vahan": {"dataset_id": dataset.dataset_id if dataset else "Not available",
                  "version": dataset.version_number if dataset else "-",
                  "status": ("Synthetic demo dataset" if dataset.source_type == "synthetic" else "Imported - unverified") if dataset else "No dataset selected",
                  "source": dataset.source_name if dataset else "Not available",
                  "date_range": f"{dataset.date_start} to {dataset.date_end}" if dataset else "Not available",
                  "registrations": sum(monthly.values()), "categories": dict(categories)},
        "gis": {"analysis_id": analysis.analysis_id if analysis else "Not available",
                "version": analysis.version_number if analysis else "-",
                "known_chargers": (analysis.summary or {}).get("existing_known_chargers", 0) if analysis else 0,
                "high_gap_cells": len(cells), "gap_cells": (analysis.summary or {}).get("gap_cells", 0) if analysis else 0,
                "charger_snapshot_date": analysis.charger_snapshot_date if analysis else "Not available",
                "map_note": "Preview only. Missing or inconsistent report inputs are listed on page 1."},
        "candidates": sites,
        "budget": {"scenario_id": scenario.id if scenario else "Not available",
                   "scenario_name": scenario.name if scenario else "No scenario saved",
                   "funded_count": len(sites), "capex": money(result.get("total_capex_paise", 0)) if scenario else NOT_INCLUDED,
                   "annual_opex": money(result.get("annual_opex_paise", 0)) if scenario else NOT_INCLUDED,
                   "remaining": money(result.get("budget_remaining_paise", 0)) if scenario else NOT_INCLUDED,
                   "cost_assumption_version": "Not available",
                   "breakdown": [{"name": key.replace("_cost_paise", "").title(), "value": money(value)} for key, value in totals.items()]},
        "impact": {"high_gap_baseline": len(cells), "high_gap_near_funded": len(near_cells),
                   "portfolio_benefit": result.get("portfolio_benefit", "Not available"),
                   "method": "Incomplete preview. Fill the listed inputs before saving a report."},
        "sources": [source for source in (
            f"VAHAN: {dataset.source_name}" if dataset else None,
            f"Chargers: BEE directory snapshot {analysis.charger_snapshot_date}" if analysis else None,
            f"Budget scenario: {scenario.name}" if scenario else None) if source],
        "limitations": ["This is an incomplete preview and cannot be saved as a report version."],
        "officer": {"name": officer.name, "organization": officer.organization or "Not recorded",
                    "remarks": remarks or {"observations": "", "implementation_notes": "", "administrative_remarks": ""}},
        "editorial": {key: str((edits or {}).get(key, "")).strip() for key in (
            "executive_summary", "registration_analysis", "location_notes", "budget_notes", "recommendations")},
        "meta": {"generated_at": datetime.now(timezone.utc).isoformat(), "status": "preview",
                 "version": "PREVIEW", "demo": True, "missing": missing},
        "charts": {"registrations": _chart(list(monthly.items())[-10:]),
                   "categories": _chart(sorted(categories.items(), key=lambda pair: -pair[1])[:6]),
                   "budget": _chart([(key.replace("_cost_paise", "").title(), value // 100) for key, value in totals.items()]),
                   "impact": _chart([("High-gap cells", len(cells)), ("Near selected sites", len(near_cells))])},
        "maps": {"sites": map_image},
    }
    return context, missing


def render_pdf(context: dict) -> bytes:
    """Render the repository's existing HTML template with no external resource access."""
    env = Environment(loader=FileSystemLoader(TEMPLATE_ROOT), autoescape=select_autoescape(["html", "xml"]))
    env.filters["format_number"] = lambda value: f"{value:,}"
    html = env.get_template(TEMPLATE_NAME).render(**context)
    output = BytesIO()
    result = pisa.CreatePDF(html, dest=output, link_callback=lambda uri, *_: uri if uri.startswith("data:image/png;base64,") else None)
    if result.err:
        raise ValueError("PDF rendering failed; the report was not saved.")
    document = output.getvalue()
    if len(document) > 8_000_000:
        raise ValueError("The report PDF is too large. Reduce the written content and preview again.")
    pages = len(PdfReader(BytesIO(document)).pages)
    if pages > 5:
        raise ValueError("The report text exceeds five pages. Shorten the custom wording or officer remarks and preview again.")
    if pages < 5:
        raise ValueError("The report template rendered fewer than five pages; the report was not saved.")
    return document
