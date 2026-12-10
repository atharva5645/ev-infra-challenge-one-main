"""Protected Phase 3 GIS screening and officer candidate decisions."""
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from shapely.geometry import mapping, shape
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AuditEvent, Officer, ProjectGisAnalysis, ProjectGisCandidate, ProjectGisPoiSnapshot
from app.db.session import get_db
from app.security.auth import approved_officer
from app.security.projects import accessible_project
from app.models.projects import project_dict, project_settings
from app.services.gis_geography import available_geographies, contains_point, district_boundaries_for_state, resolve_project_boundary, validate_officer_boundary
from app.services.gis_osm import get_osm_snapshot
from app.services.gis_scoring import (ALGORITHM_VERSION, GAP_WEIGHTS, SITE_WEIGHTS, PENDING_VERIFICATION, activity_score,
                                      haversine_km, road_access_score, suitability_score, validate_weights)
from app.services.project_gis import (BORDER_CHARGER_CONTEXT_KM, analysis_dict, candidate_dict, candidates_for_analysis, cells_for_analysis,
                                      charger_context, known_chargers, latest_analysis, nearest_charger_km, nearest_road_km,
                                      nearby_activity, refresh_candidates, run_analysis, _road_index)

router = APIRouter(prefix="/api/v1/projects/{project_id}", tags=["project GIS"])


class AnalyzeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    resolution: int | None = Field(default=None, ge=5, le=7)
    gap_weights: dict[str, float] | None = None
    site_weights: dict[str, float] | None = None


class PlanningBoundaryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    geometry: dict


class CandidateChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    recommendation_status: str = Field(pattern="^(recommended|shortlisted|rejected|needs_review)$")
    planning_notes: str | None = Field(default=None, max_length=4000)


class ManualCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=3, max_length=240)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    planning_notes: str | None = Field(default=None, max_length=4000)


async def _project(db: AsyncSession, project_id: int, officer: Officer, *, edit: bool = False):
    return await accessible_project(db, project_id, officer, edit=edit)


@router.get("/gis/geographies")
async def get_geographies(project_id: int, officer: Officer = Depends(approved_officer),
                          db: AsyncSession = Depends(get_db)) -> dict:
    await _project(db, project_id, officer)
    return {"success": True, "data": available_geographies()}


@router.get("/gis/state-boundary")
async def get_state_boundary(project_id: int, officer: Officer = Depends(approved_officer),
                             db: AsyncSession = Depends(get_db)) -> dict:
    project = await _project(db, project_id, officer)
    try:
        state_project = type("StateProject", (), {"geography_type": "state", "state": project.state})()
        boundary, _ = resolve_project_boundary(state_project)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"success": True, "data": boundary}


@router.put("/gis/planning-boundary")
async def save_planning_boundary(project_id: int, payload: PlanningBoundaryRequest,
                                 officer: Officer = Depends(approved_officer),
                                 db: AsyncSession = Depends(get_db)) -> dict:
    project = await _project(db, project_id, officer, edit=True)
    if project.geography_type not in {"city", "highway_corridor", "custom"}:
        raise HTTPException(422, "Officer-defined boundaries apply to city, corridor and custom projects.")
    try:
        polygon = validate_officer_boundary(payload.geometry, project.state)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    project.planning_boundary_geojson = mapping(polygon)
    project.revision += 1
    project.updated_at = datetime.now(timezone.utc)
    db.add(AuditEvent(actor_officer_id=officer.id, project_id=project.id,
                      event_type="PROJECT_BOUNDARY_UPDATED", event_metadata={"geography_type": project.geography_type}))
    await db.commit()
    await db.refresh(project)
    return {"success": True, "data": project_dict(project, access="owner" if project.owner_officer_id == officer.id else "editor")}


@router.post("/gis/analyze", status_code=201)
async def analyze(project_id: int, payload: AnalyzeRequest, officer: Officer = Depends(approved_officer),
                  db: AsyncSession = Depends(get_db)) -> dict:
    project = await _project(db, project_id, officer, edit=True)
    try:
        resolve_project_boundary(project)
        settings = project_settings(project).analysis
        resolution = payload.resolution or settings.resolution
        if project.geography_type == "state" and resolution != 5:
            raise ValueError("State analysis uses H3 resolution 5 to keep the map and results bounded.")
        gap_weights = validate_weights(payload.gap_weights if payload.gap_weights is not None else settings.gap_weights, GAP_WEIGHTS)
        site_weights = validate_weights(payload.site_weights if payload.site_weights is not None else settings.site_weights, SITE_WEIGHTS)
        analysis = await run_analysis(db, project, officer.id, resolution=resolution,
                                      gap_weights=gap_weights, site_weights=site_weights)
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(422 if isinstance(exc, ValueError) else 503, str(exc)) from exc
    return {"success": True, "data": analysis_dict(analysis)}


@router.get("/gis/analysis")
async def get_analysis(project_id: int, version: int | None = Query(default=None, ge=1), officer: Officer = Depends(approved_officer),
                       db: AsyncSession = Depends(get_db)) -> dict:
    await _project(db, project_id, officer)
    analysis = await _analysis(db, project_id, version)
    return {"success": True, "data": analysis_dict(analysis) if analysis else None}


async def _analysis(db: AsyncSession, project_id: int, version: int | None):
    if version is None:
        return await latest_analysis(db, project_id)
    analysis = (await db.execute(select(ProjectGisAnalysis).where(
        ProjectGisAnalysis.project_id == project_id, ProjectGisAnalysis.version_number == version,
    ))).scalar_one_or_none()
    if analysis is None:
        raise HTTPException(404, "GIS analysis version not found in this project.")
    return analysis


@router.get("/gis/analyses")
async def get_analyses(project_id: int, officer: Officer = Depends(approved_officer),
                       db: AsyncSession = Depends(get_db)) -> dict:
    await _project(db, project_id, officer)
    analyses = (await db.execute(select(ProjectGisAnalysis).where(
        ProjectGisAnalysis.project_id == project_id).order_by(ProjectGisAnalysis.version_number.desc())
    )).scalars().all()
    return {"success": True, "data": [analysis_dict(item) for item in analyses]}


@router.post("/gis/candidates/refresh")
async def refresh_candidate_sites(project_id: int, officer: Officer = Depends(approved_officer),
                                  db: AsyncSession = Depends(get_db)) -> dict:
    project = await _project(db, project_id, officer, edit=True)
    analysis = await latest_analysis(db, project_id)
    if analysis is None:
        raise HTTPException(409, "Run GIS analysis before retrying candidate generation.")
    try:
        current_boundary, _ = resolve_project_boundary(project)
    except ValueError as exc:
        raise HTTPException(409, "Choose a source-backed project geography and run GIS analysis first.") from exc
    if current_boundary["metadata"]["shape_id"] != analysis.boundary_shape_id:
        raise HTTPException(409, "Run GIS analysis for the current project geography before retrying candidates.")
    result = await refresh_candidates(db, project, analysis, officer.id)
    return {"success": True, "data": result}


@router.get("/gis/source-status")
async def source_status(project_id: int, officer: Officer = Depends(approved_officer),
                        db: AsyncSession = Depends(get_db)) -> dict:
    project = await _project(db, project_id, officer)
    analysis = await latest_analysis(db, project_id)
    try:
        current_boundary, current_geometry = resolve_project_boundary(project)
    except ValueError as exc:
        if not analysis:
            raise HTTPException(422, str(exc)) from exc
        current_boundary = current_geometry = None
    if analysis and (current_boundary is None or analysis.boundary_shape_id == current_boundary["metadata"]["shape_id"]):
        boundary_file = analysis.boundary_geojson
        boundary = shape(boundary_file["features"][0]["geometry"])
    else:
        analysis = None
        boundary_file, boundary = current_boundary, current_geometry
    chargers = await known_chargers(db, boundary)
    metadata = analysis.source_metadata if analysis else {}
    generation = metadata.get("candidate_generation", {})
    from app.services.project_gis import candidate_generation_status
    if analysis is None:
        cached, cache_status = await get_osm_snapshot(boundary_file, boundary, fetch=False)
        generation = {"poi_source_status": "unavailable" if cache_status == "osm_snapshot_unavailable" else
                      "stale" if cache_status == "stale_snapshot" else "cached",
                      "poi_feature_count": len(cached["pois"]), "candidate_generation_status": "unavailable",
                      "candidate_count": 0, "message": "Run GIS analysis to generate candidates."}
        metadata = {"osm": cached["metadata"]}
    elif not generation:
        generation = candidate_generation_status(metadata.get("data_status", "osm_snapshot_unavailable"),
                                                 analysis.summary.get("mapped_pois", 0) if analysis else 0,
                                                 analysis.summary.get("candidate_locations", 0) if analysis else 0)
    return {"success": True, "data": {
        "boundary": {"status": boundary_file["metadata"]["status"], "name": boundary_file["metadata"]["source_boundary_name"],
                     "shape_id": boundary_file["metadata"]["shape_id"]},
        "known_chargers": {"status": "directory_snapshot", "count": len(chargers),
                           "snapshot_date": analysis.charger_snapshot_date if analysis else None},
        "osm_pois": {"status": generation["poi_source_status"], "feature_count": generation["poi_feature_count"],
                     "retrieved_at": metadata.get("osm", {}).get("retrieved_at"),
                     "snapshot_id": metadata.get("poi_snapshot_id")},
        "candidates": {"status": generation["candidate_generation_status"],
                       "count": generation["candidate_count"], "message": generation["message"],
                       "last_updated_at": metadata.get("candidate_refreshed_at") or (analysis.created_at.isoformat() if analysis else None)},
    }}


@router.get("/gis/gaps")
async def get_gaps(project_id: int, version: int | None = Query(default=None, ge=1), officer: Officer = Depends(approved_officer),
                   db: AsyncSession = Depends(get_db)) -> dict:
    await _project(db, project_id, officer)
    analysis = await _analysis(db, project_id, version)
    return {"success": True, "data": {"analysis": analysis_dict(analysis) if analysis else None,
                                     "cells": await cells_for_analysis(db, analysis.id) if analysis else []}}


@router.get("/gis/layers")
async def get_layers(project_id: int, version: int | None = Query(default=None, ge=1), officer: Officer = Depends(approved_officer),
                     db: AsyncSession = Depends(get_db)) -> dict:
    project = await _project(db, project_id, officer)
    analysis = await _analysis(db, project_id, version)
    try:
        try:
            current_boundary, _ = resolve_project_boundary(project)
        except ValueError:
            if analysis is None:
                raise
            current_boundary = None
        current_changed = analysis is not None and current_boundary is not None and current_boundary["metadata"]["shape_id"] != analysis.boundary_shape_id
        boundary_file, boundary = (analysis.boundary_geojson, shape(analysis.boundary_geojson["features"][0]["geometry"])) \
            if analysis and (version is not None or not current_changed) else resolve_project_boundary(project)
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(422, str(exc)) from exc
    chargers, nearby_chargers = await charger_context(db, boundary)
    stored_id = analysis.source_metadata.get("poi_snapshot_id") if analysis else None
    stored = (await db.execute(select(ProjectGisPoiSnapshot).where(
        ProjectGisPoiSnapshot.id == stored_id, ProjectGisPoiSnapshot.project_id == project_id,
        ProjectGisPoiSnapshot.geography_reference == boundary_file["metadata"]["shape_id"]
    ))).scalar_one_or_none() if stored_id else None
    snapshot, status = (stored.payload, analysis.source_metadata.get("data_status", "cached_snapshot")) if stored and stored.payload \
        else await get_osm_snapshot(boundary_file, boundary, fetch=False)
    roads, pois, source = snapshot["roads"], snapshot["pois"], snapshot["metadata"] if status != "osm_snapshot_unavailable" else None
    district_boundaries = (district_boundaries_for_state(boundary_file["metadata"]["state"])
                           if boundary_file["metadata"]["geography_type"] == "state"
                           else {"type": "FeatureCollection", "features": []})
    return {"success": True, "data": {"boundary": boundary_file, "district_boundaries": district_boundaries,
                                     "chargers": chargers,
                                     "nearby_chargers": nearby_chargers, "border_context_km": BORDER_CHARGER_CONTEXT_KM,
                                     "roads": roads, "pois": pois, "osm_metadata": source,
                                     "data_status": status,
                                     "analysis_geography_matches_project": analysis is None or (current_boundary is not None and current_boundary["metadata"]["shape_id"] == analysis.boundary_shape_id)}}


@router.get("/candidates")
async def get_candidates(project_id: int, version: int | None = Query(default=None, ge=1), officer: Officer = Depends(approved_officer),
                         db: AsyncSession = Depends(get_db)) -> dict:
    await _project(db, project_id, officer)
    analysis = await _analysis(db, project_id, version)
    return {"success": True, "data": {"analysis": analysis_dict(analysis) if analysis else None,
                                     "candidates": await candidates_for_analysis(db, analysis.id) if analysis else []}}


@router.patch("/candidates/{candidate_id}")
async def change_candidate(project_id: int, candidate_id: str, payload: CandidateChange,
                           officer: Officer = Depends(approved_officer), db: AsyncSession = Depends(get_db)) -> dict:
    await _project(db, project_id, officer, edit=True)
    candidate = (await db.execute(select(ProjectGisCandidate).where(
        ProjectGisCandidate.project_id == project_id, ProjectGisCandidate.candidate_id == candidate_id,
    ))).scalar_one_or_none()
    if candidate is None:
        raise HTTPException(404, "Candidate not found in this project.")
    candidate.recommendation_status = payload.recommendation_status
    if "planning_notes" in payload.model_fields_set:
        candidate.planning_notes = payload.planning_notes
    db.add(AuditEvent(actor_officer_id=officer.id, project_id=project_id, event_type="GIS_CANDIDATE_UPDATED",
                      event_metadata={"candidate_id": candidate_id, "status": candidate.recommendation_status}))
    await db.commit()
    return {"success": True, "data": candidate_dict(candidate)}


@router.delete("/candidates/{candidate_id}")
async def delete_manual_candidate(project_id: int, candidate_id: str, officer: Officer = Depends(approved_officer),
                                  db: AsyncSession = Depends(get_db)) -> dict:
    await _project(db, project_id, officer, edit=True)
    candidate = (await db.execute(select(ProjectGisCandidate).where(
        ProjectGisCandidate.project_id == project_id, ProjectGisCandidate.candidate_id == candidate_id,
    ))).scalar_one_or_none()
    if candidate is None:
        raise HTTPException(404, "Candidate not found in this project.")
    if candidate.source_type != "officer_manual":
        raise HTTPException(409, "Only officer-added manual candidates can be removed.")
    analysis = await latest_analysis(db, project_id)
    if analysis is None or candidate.analysis_id != analysis.id:
        raise HTTPException(409, "Only a manual candidate in the latest analysis can be removed.")
    db.add(AuditEvent(actor_officer_id=officer.id, project_id=project_id, event_type="GIS_MANUAL_CANDIDATE_REMOVED",
                      event_metadata={"candidate_id": candidate_id, "analysis_id": candidate.analysis_id}))
    await db.delete(candidate)
    await db.commit()
    return {"success": True, "data": {"candidate_id": candidate_id}}


@router.post("/candidates/manual", status_code=201)
async def manual_candidate(project_id: int, payload: ManualCandidate, officer: Officer = Depends(approved_officer),
                           db: AsyncSession = Depends(get_db)) -> dict:
    project = await _project(db, project_id, officer, edit=True)
    analysis = await latest_analysis(db, project_id)
    if analysis is None:
        raise HTTPException(409, "Run GIS analysis before adding a manual candidate.")
    try:
        current_boundary, _ = resolve_project_boundary(project)
    except ValueError as exc:
        raise HTTPException(409, "Choose a source-backed state or district and run a new analysis first.") from exc
    if current_boundary["metadata"]["shape_id"] != analysis.boundary_shape_id:
        raise HTTPException(409, "Run a new GIS analysis for the current project geography before adding a manual candidate.")
    boundary = shape(analysis.boundary_geojson["features"][0]["geometry"])
    if not contains_point(boundary, payload.latitude, payload.longitude):
        raise HTTPException(422, "Manual candidate must be inside the validated project boundary.")
    point = (payload.latitude, payload.longitude)
    existing = (await db.execute(select(ProjectGisCandidate).where(ProjectGisCandidate.analysis_id == analysis.id))).scalars().all()
    if any(haversine_km(point, (item.latitude, item.longitude)) < 0.05 for item in existing):
        raise HTTPException(409, "Another candidate is within 50 metres of this point.")
    cells = await cells_for_analysis(db, analysis.id)
    cell = min(cells, key=lambda item: haversine_km(point, (item["center_lat"], item["center_lon"])))
    inside_chargers, border_chargers = await charger_context(db, boundary)
    scoring_chargers = inside_chargers + border_chargers if analysis.algorithm_version == ALGORITHM_VERSION else inside_chargers
    distance = nearest_charger_km(point, scoring_chargers)
    try:
        snapshot, _ = await get_osm_snapshot(analysis.boundary_geojson, boundary, fetch=False)
        roads, road_tree = _road_index(snapshot)
        road_km = nearest_road_km(point, roads, road_tree)
        nearby = nearby_activity(point, snapshot["pois"])
    except (FileNotFoundError, ValueError):
        road_km, nearby = None, 0
    road = road_access_score(road_km)
    activity = activity_score(nearby)
    separation = min(100.0, distance * 20) if distance is not None else 0.0
    demand = cell["estimated_demand_score"]
    score = suitability_score(demand, cell["coverage_gap_score"], road, activity, separation, analysis.site_weights)
    candidate = ProjectGisCandidate(
        candidate_id=f"P{project_id}-GIS{analysis.version_number}-MAN{uuid4().hex[:16].upper()}",
        analysis_id=analysis.id, project_id=project_id, name=payload.name.strip(),
        latitude=payload.latitude, longitude=payload.longitude, source_type="officer_manual",
        source_object_id=None, poi_type="officer_manual", road_access_score=road,
        activity_score=activity, demand_score=demand, coverage_gap_score=cell["coverage_gap_score"],
        separation_score=round(separation, 2), suitability_score=score,
        nearest_charger_distance_km=round(distance, 2) if distance is not None else None,
        recommendation_status="needs_review", verification_status="field_verification_required",
        planning_notes=payload.planning_notes,
        reasons=["Officer-selected map point inside the validated district boundary.",
                 "Analytical score is a screening index; this location is not an algorithm-generated POI."],
        pending_verification=PENDING_VERIFICATION,
    )
    db.add(candidate)
    db.add(AuditEvent(actor_officer_id=officer.id, project_id=project_id, event_type="GIS_MANUAL_CANDIDATE_ADDED",
                      event_metadata={"candidate_id": candidate.candidate_id}))
    await db.commit()
    return {"success": True, "data": candidate_dict(candidate)}
