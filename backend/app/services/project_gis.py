"""Project GIS screening over source-traceable Indian administrative areas."""
from collections import Counter
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import os

import h3
from shapely.geometry import Point, shape
from shapely.ops import nearest_points
from shapely.strtree import STRtree
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (AuditEvent, ChargerUnified, Project, ProjectGisAnalysis,
                           ProjectGisCandidate, ProjectGisCell, ProjectGisPoiSnapshot, VahanRegistration)
from app.models.explainability import BEE_DATA_SOURCE
from app.services.gis_geography import clipped_h3_cells, contains_point, resolve_project_boundary
from app.services.gis_osm import FRESHNESS_DAYS, get_osm_snapshot
from app.services.gis_scoring import (ALGORITHM_VERSION, PENDING_VERIFICATION, activity_score, gap_score,
                                      haversine_km, nearby_charger_count, road_access_score, suitability_score)
from app.services.vahan_analysis import active_dataset, ensure_demo_dataset
from app.services.vahan_validation import district_matches

CANDIDATE_TYPES = {"fuel", "parking", "bus_station", "marketplace", "mall", "station", "services", "hospital"}


def _distance_setting(name: str, default: float) -> float:
    try:
        value = float(os.getenv(name, str(default)))
    except ValueError as exc:
        raise ValueError(f"{name} must be a distance in kilometres.") from exc
    if not 0 <= value <= 5:
        raise ValueError(f"{name} must be between 0 and 5 kilometres.")
    return value


MIN_CHARGER_SEPARATION_KM = _distance_setting("GIS_MIN_CHARGER_SEPARATION_KM", 0.3)
MIN_CANDIDATE_SPACING_KM = _distance_setting("GIS_MIN_CANDIDATE_SPACING_KM", 0.5)
REFRESH_COOLDOWN_SECONDS = 60
BORDER_CHARGER_CONTEXT_KM = 25
TYPE_LABELS = {"fuel": "Fuel station", "parking": "Parking facility", "bus_station": "Bus station",
               "marketplace": "Market", "mall": "Shopping mall", "station": "Railway station",
               "services": "Highway service area", "hospital": "Hospital",
               "officer_manual": "Officer manual candidate"}


def poi_type(poi: dict) -> str:
    return poi.get("amenity") or poi.get("shop") or poi.get("railway") or poi.get("highway") or "other"


def nearest_charger_km(point: tuple[float, float], chargers: list[dict]) -> float | None:
    return min((haversine_km(point, (item["latitude"], item["longitude"])) for item in chargers), default=None)


def nearest_road_km(point: tuple[float, float], roads: list, tree: STRtree | None) -> float | None:
    if tree is None:
        return None
    location = Point(point[1], point[0])
    road = roads[int(tree.nearest(location))]
    closest = nearest_points(location, road)[1]
    return haversine_km(point, (closest.y, closest.x))


def nearby_activity(point: tuple[float, float], pois: list[dict]) -> int:
    return sum(haversine_km(point, (poi["latitude"], poi["longitude"])) <= 3 for poi in pois)


def split_charger_context(rows, boundary, radius_km: float = BORDER_CHARGER_CONTEXT_KM) -> tuple[list[dict], list[dict]]:
    """Keep the project count distinct from directory records just over its border."""
    inside, outside = [], []
    min_lon, min_lat, max_lon, max_lat = boundary.bounds
    padding = radius_km / 80  # Conservative longitude/latitude prefilter for India.
    for row in rows:
        if row.latitude is None or row.longitude is None:
            continue
        record = {"id": row.source_id or str(row.charger_id), "name": row.station_name,
                  "latitude": row.latitude, "longitude": row.longitude, "source": row.source_name,
                  "state": getattr(row, "state_name", None), "district": getattr(row, "district_name", None),
                  "address": getattr(row, "address", None)}
        if contains_point(boundary, row.latitude, row.longitude):
            inside.append(record)
        elif (min_lat - padding <= row.latitude <= max_lat + padding
              and min_lon - padding <= row.longitude <= max_lon + padding):
            point = Point(row.longitude, row.latitude)
            edge = nearest_points(point, boundary)[1]
            distance = haversine_km((row.latitude, row.longitude), (edge.y, edge.x))
            if distance <= radius_km:
                outside.append({**record, "distance_to_boundary_km": round(distance, 2)})
    return inside, outside


async def charger_context(db: AsyncSession, boundary) -> tuple[list[dict], list[dict]]:
    rows = (await db.execute(select(ChargerUnified))).scalars().all()
    return split_charger_context(rows, boundary)


async def known_chargers(db: AsyncSession, boundary) -> list[dict]:
    rows = (await db.execute(select(ChargerUnified))).scalars().all()
    return [{"id": row.source_id or str(row.charger_id), "name": row.station_name,
             "latitude": row.latitude, "longitude": row.longitude, "source": row.source_name}
            for row in rows if row.latitude is not None and row.longitude is not None
            and contains_point(boundary, row.latitude, row.longitude)]


def _road_index(snapshot: dict) -> tuple[list, STRtree | None]:
    roads = [shape(item["geometry"]) for item in snapshot["roads"]]
    return roads, STRtree(roads) if roads else None


def _candidate_dict(item: ProjectGisCandidate) -> dict:
    return {"candidate_id": item.candidate_id, "name": item.name, "latitude": item.latitude,
            "longitude": item.longitude, "source_type": item.source_type,
            "source_object_id": item.source_object_id, "poi_type": item.poi_type,
            "snapshot_id": item.snapshot_id, "source_retrieved_at": item.source_retrieved_at,
            "source_last_seen_at": item.source_last_seen_at, "is_active": item.is_active,
            "road_access_score": item.road_access_score, "activity_score": item.activity_score,
            "demand_score": item.demand_score, "coverage_gap_score": item.coverage_gap_score,
            "separation_score": item.separation_score, "suitability_score": item.suitability_score,
            "nearest_charger_distance_km": item.nearest_charger_distance_km,
            "recommendation_status": item.recommendation_status, "verification_status": item.verification_status,
            "planning_notes": item.planning_notes, "reasons": item.reasons,
            "pending_verification": item.pending_verification, "analysis_id": item.analysis_id}


def candidate_dict(item: ProjectGisCandidate) -> dict:
    return _candidate_dict(item)


def analysis_dict(item: ProjectGisAnalysis) -> dict:
    return {"analysis_id": item.analysis_id, "version_number": item.version_number,
            "project_id": item.project_id, "vahan_dataset_id": item.vahan_dataset_id,
            "boundary_shape_id": item.boundary_shape_id, "boundary_source_version": item.boundary_source_version,
            "charger_snapshot_date": item.charger_snapshot_date, "osm_snapshot_at": item.osm_snapshot_at,
            "algorithm_version": item.algorithm_version, "gap_weights": item.gap_weights,
            "site_weights": item.site_weights, "source_metadata": item.source_metadata,
            "summary": item.summary, "created_at": item.created_at.isoformat()}


async def latest_analysis(db: AsyncSession, project_id: int) -> ProjectGisAnalysis | None:
    return (await db.execute(select(ProjectGisAnalysis).where(ProjectGisAnalysis.project_id == project_id)
                             .order_by(ProjectGisAnalysis.version_number.desc()).limit(1))).scalar_one_or_none()


def _snapshot_age_status(snapshot: dict) -> str:
    try:
        stamp = datetime.fromisoformat(snapshot["metadata"]["retrieved_at"].replace("Z", "+00:00"))
        return "stale_snapshot" if datetime.now(timezone.utc) - stamp.astimezone(timezone.utc) > timedelta(days=FRESHNESS_DAYS) else "cached_snapshot"
    except (KeyError, TypeError, ValueError):
        return "stale_snapshot"


async def latest_poi_snapshot(db: AsyncSession, project_id: int, shape_id: str) -> ProjectGisPoiSnapshot | None:
    return (await db.execute(select(ProjectGisPoiSnapshot).where(
        ProjectGisPoiSnapshot.project_id == project_id,
        ProjectGisPoiSnapshot.geography_reference == shape_id,
        ProjectGisPoiSnapshot.status.in_(("live", "cached", "stale")),
    ).order_by(ProjectGisPoiSnapshot.id.desc()).limit(1))).scalar_one_or_none()


async def project_osm_snapshot(db: AsyncSession, project: Project, boundary_file: dict, boundary,
                               *, refresh: bool = False) -> tuple[dict, str, int | None]:
    """Prefer an immutable DB snapshot; only refresh explicitly contacts Overpass."""
    shape_id = boundary_file["metadata"]["shape_id"]
    previous = await latest_poi_snapshot(db, project.id, shape_id)
    if previous and previous.payload and not refresh and _snapshot_age_status(previous.payload) == "cached_snapshot":
        return previous.payload, "cached_snapshot", previous.id
    snapshot, status = await get_osm_snapshot(boundary_file, boundary, fetch=True, refresh=refresh)
    if status == "osm_snapshot_unavailable" and previous:
        snapshot, status = previous.payload, _snapshot_age_status(previous.payload)
        return snapshot, status, previous.id
    if status == "osm_snapshot_unavailable":
        db.add(ProjectGisPoiSnapshot(
            project_id=project.id, geography_reference=shape_id, source="OpenStreetMap via Overpass API",
            retrieved_at=None, status="failed", query_hash=sha256(shape_id.encode()).hexdigest(),
            feature_count=0, payload=None, source_version=None,
            error_message=snapshot["metadata"].get("poi_coverage", "OSM POI retrieval unavailable."),
        ))
        await db.flush()
        return snapshot, status, None
    source_status = "live" if status in {"fetched_snapshot", "partial_snapshot"} else "stale" if status == "stale_snapshot" else "cached"
    record = ProjectGisPoiSnapshot(
        project_id=project.id, geography_reference=shape_id, source="OpenStreetMap via Overpass API",
        retrieved_at=snapshot["metadata"].get("retrieved_at"), status=source_status,
        query_hash=snapshot["metadata"].get("query_hash") or sha256(f"legacy:{shape_id}".encode()).hexdigest(),
        feature_count=len(snapshot["pois"]), payload=snapshot,
        source_version=snapshot["metadata"].get("osm_data_timestamp"), error_message=None,
    )
    db.add(record)
    await db.flush()
    return snapshot, status, record.id


def candidate_generation_status(osm_status: str, poi_count: int, candidate_count: int) -> dict:
    source_status = ("unavailable" if osm_status == "osm_snapshot_unavailable" else
                     "stale" if osm_status == "stale_snapshot" else
                     "cached" if osm_status == "cached_snapshot" else "live")
    generation = "unavailable" if source_status == "unavailable" else "partial" if poi_count == 0 or osm_status in {"partial_snapshot", "stale_snapshot"} else "success"
    message = ("OpenStreetMap POI data could not be retrieved and no cached snapshot exists." if generation == "unavailable"
               else f"{candidate_count} candidates screened from {source_status} OpenStreetMap data.")
    return {"poi_source_status": source_status, "poi_feature_count": poi_count,
            "candidate_generation_status": generation, "candidate_count": candidate_count, "message": message}


def _explanations(poi: dict, distance: float | None, road_km: float | None,
                  activity_count: int, demand_available: bool, gap: float) -> list[str]:
    reasons = [f"Mapped {TYPE_LABELS.get(poi_type(poi), 'activity POI').lower()} (OpenStreetMap {poi['osm_id']})."]
    reasons.append(f"Surrounding H3 cell has a coverage gap index of {gap:.1f}/100 under the selected screening weights.")
    if distance is not None:
        reasons.append(f"{distance:.1f} km from the nearest known charger, straight-line distance.")
    else:
        reasons.append("No known charger coordinates in the project boundary; separation is unverified.")
    if road_km is not None:
        reasons.append(f"{road_km:.1f} km straight-line from a mapped trunk or primary road; road entry is unverified.")
    if activity_count:
        reasons.append(f"{activity_count} selected mapped activity POI(s) within 3 km.")
    if demand_available:
        reasons.append("Historical district registrations provide uniform regional context, not site-level demand.")
    return reasons


def _rank_candidates(pois: list[dict], boundary, chargers: list[dict], cell_rows: list[dict],
                     roads: list, road_tree: STRtree | None, resolution: int, demand_score: float,
                     site_weights: dict) -> tuple[list[dict], list[dict]]:
    cell_by_id = {row["cell_id"]: row for row in cell_rows}
    candidates = []
    seen_objects = set()
    for poi in pois:
        kind = poi_type(poi)
        if kind not in CANDIDATE_TYPES or poi["osm_id"] in seen_objects:
            continue
        seen_objects.add(poi["osm_id"])
        point = (poi["latitude"], poi["longitude"])
        if not contains_point(boundary, *point):
            continue
        distance = nearest_charger_km(point, chargers)
        if distance is not None and distance < MIN_CHARGER_SEPARATION_KM:
            continue
        cell = cell_by_id.get(h3.latlng_to_cell(*point, resolution))
        if cell is None:
            cell = min(cell_rows, key=lambda row: haversine_km(point, (row["center_lat"], row["center_lon"])))
        road_km = nearest_road_km(point, roads, road_tree)
        road = road_access_score(road_km)
        activity_count = nearby_activity(point, pois)
        activity = activity_score(activity_count)
        separation = min(100.0, distance * 20) if distance is not None else 0.0
        score = suitability_score(demand_score, cell["coverage_gap_score"], road, activity, separation, site_weights)
        candidates.append({"poi": poi, "point": point, "kind": kind, "distance": distance,
                           "road_km": road_km, "road": road, "activity": activity,
                           "activity_count": activity_count, "separation": separation,
                           "gap": cell["coverage_gap_score"], "score": score})
    candidates.sort(key=lambda item: (-item["score"], item["poi"]["osm_id"]))
    unique = []
    for item in candidates:
        if any(haversine_km(item["point"], accepted["point"]) < MIN_CANDIDATE_SPACING_KM for accepted in unique):
            continue
        unique.append(item)
    return candidates, unique


async def run_analysis(db: AsyncSession, project: Project, officer_id: int, *, resolution: int,
                       gap_weights: dict[str, float], site_weights: dict[str, float]) -> ProjectGisAnalysis:
    boundary_file, boundary = resolve_project_boundary(project)
    snapshot, osm_status, snapshot_id = await project_osm_snapshot(db, project, boundary_file, boundary)
    chargers, border_chargers = await charger_context(db, boundary)
    scoring_chargers = chargers + border_chargers
    await ensure_demo_dataset(db, project)
    dataset = await active_dataset(db, project.id)
    if dataset and (dataset.state.casefold() != project.state.casefold()
                    or (project.geography_type == "district" and not district_matches(dataset.district or "", project.district or "", project.state))
                    or (project.geography_type == "state" and dataset.district)):
        dataset = None
    recorded = None
    if dataset:
        recorded = (await db.execute(select(func.sum(VahanRegistration.registration_count)).where(
            VahanRegistration.dataset_id == dataset.id))).scalar_one()
    # A neutral, uniform regional context prevents district totals from being
    # misallocated to individual neighborhoods or mistaken for active stock.
    demand_score = 50.0 if recorded is not None else 0.0
    pois = snapshot["pois"]
    roads, road_tree = _road_index(snapshot)
    charger_cells = Counter(h3.latlng_to_cell(item["latitude"], item["longitude"], resolution) for item in chargers)
    charger_points = [(item["latitude"], item["longitude"]) for item in scoring_chargers]
    cell_rows = []
    for cell_id, lat, lon, geometry in clipped_h3_cells(boundary, resolution):
        point = (lat, lon)
        count = charger_cells[cell_id]
        distance = nearest_charger_km(point, scoring_chargers)
        road_km = nearest_road_km(point, roads, road_tree)
        road = road_access_score(road_km)
        activity = activity_score(nearby_activity(point, pois))
        # Charger counts inside a single H3 cell are sparse at this resolution.
        # Use a transparent straight-line proximity window for the scarcity
        # factor while retaining the exact in-cell count in the stored row.
        nearby_chargers = nearby_charger_count(point, charger_points)
        gap = gap_score(nearby_chargers, distance, road, activity, demand_score, gap_weights)
        row = dict(cell_id=cell_id, center_lat=round(lat, 6), center_lon=round(lon, 6), geometry=geometry,
                   existing_charger_count=count,
                   nearest_charger_distance_km=round(distance, 2) if distance is not None else None,
                   road_access_score=road, poi_activity_score=activity, estimated_demand_score=demand_score,
                   coverage_gap_score=gap, candidate_priority_score=gap)
        cell_rows.append(row)
    if not cell_rows:
        raise ValueError("The boundary generated no H3 cells at the selected resolution.")

    candidates, unique = _rank_candidates(pois, boundary, scoring_chargers, cell_rows, roads, road_tree,
                                          resolution, demand_score, site_weights)

    version = (await latest_analysis(db, project.id))
    number = version.version_number + 1 if version else 1
    metadata = {
        "boundary": boundary_file["metadata"], "osm": snapshot["metadata"],
        "charger_directory": {"source": "BEE-attributed station directory in repository",
                              "snapshot_date": BEE_DATA_SOURCE.snapshot_date,
                              "status": "known_directory_records_not_live_operational_status", "count_inside_boundary": len(chargers),
                              "count_near_border_outside": len(border_chargers), "border_context_km": BORDER_CHARGER_CONTEXT_KM},
        "vahan": {"dataset_id": dataset.dataset_id if dataset else None,
                  "source_type": dataset.source_type if dataset else "unavailable",
                  "verification_status": dataset.verification_status if dataset else "unavailable",
                  "recorded_registrations": recorded,
                  "use": "Uniform district-level context only; no local demand or active-stock inference."},
        "data_status": osm_status,
        "poi_snapshot_id": snapshot_id,
        "candidate_generation": candidate_generation_status(osm_status, len(pois), min(50, len(unique))),
        "methodology": "H3 cells are clipped to the geoBoundaries polygon. Charger scarcity counts directory records within 10 km straight-line of each cell center, including records up to 25 km outside the project border. The exact in-cell count is stored separately. Distances are straight-line. Major-road proximity and POI density are screening proxies. Scores are 0–100 weighted planning indices, not official standards.",
    }
    summary = {"existing_known_chargers": len(chargers), "nearby_border_chargers": len(border_chargers), "gap_cells": len(cell_rows),
               "high_priority_cells": sum(row["coverage_gap_score"] >= 70 for row in cell_rows),
               "candidate_pois_analyzed": len(candidates), "candidate_locations": min(50, len(unique)),
               "road_segments": len(snapshot["roads"]), "mapped_pois": len(pois),
               "warnings": ["Electrical, land and access feasibility require field verification.",
                            "Historical VAHAN registrations are not active stock or precise neighborhood demand."]
               + (["Mapped OSM points were unavailable for this run; no candidate site coordinates were invented."]
                  if osm_status == "osm_snapshot_unavailable" else [])}
    analysis = ProjectGisAnalysis(
        analysis_id=f"P{project.id}-GIS-V{number}", project_id=project.id, version_number=number,
        vahan_dataset_id=dataset.dataset_id if dataset else None,
        boundary_shape_id=boundary_file["metadata"]["shape_id"],
        boundary_source_version=boundary_file["metadata"]["source_version"],
        charger_snapshot_date=BEE_DATA_SOURCE.snapshot_date,
        osm_snapshot_at=snapshot["metadata"]["retrieved_at"], algorithm_version=ALGORITHM_VERSION,
        gap_weights=gap_weights, site_weights=site_weights,
        boundary_geojson=boundary_file, source_metadata=metadata, summary=summary,
        created_by_officer_id=officer_id,
    )
    db.add(analysis)
    await db.flush()
    db.add_all(ProjectGisCell(analysis_id=analysis.id, **row) for row in cell_rows)
    previous_candidates = (await db.execute(select(ProjectGisCandidate).where(
        ProjectGisCandidate.analysis_id == version.id))).scalars().all() if version and version.boundary_shape_id == boundary_file["metadata"]["shape_id"] else []
    previous_by_source = {item.source_object_id: item for item in previous_candidates if item.source_object_id}
    generated_sources = set()
    for rank, item in enumerate(unique[:50], start=1):
        poi = item["poi"]
        generated_sources.add(poi["osm_id"])
        previous_item = previous_by_source.get(poi["osm_id"])
        title = poi.get("name") or f"{TYPE_LABELS.get(item['kind'], 'Mapped POI')} candidate (OSM {poi['osm_id']})"
        db.add(ProjectGisCandidate(
            candidate_id=f"P{project.id}-GIS{number}-C{rank:03d}", analysis_id=analysis.id, project_id=project.id,
            name=title[:240], latitude=item["point"][0], longitude=item["point"][1],
            source_type="OpenStreetMap", source_object_id=poi["osm_id"], poi_type=item["kind"],
            snapshot_id=snapshot_id, source_retrieved_at=snapshot["metadata"].get("retrieved_at"),
            source_last_seen_at=snapshot["metadata"].get("retrieved_at"), is_active=True,
            road_access_score=item["road"], activity_score=item["activity"], demand_score=demand_score,
            coverage_gap_score=item["gap"], separation_score=round(item["separation"], 2),
            suitability_score=item["score"],
            nearest_charger_distance_km=round(item["distance"], 2) if item["distance"] is not None else None,
            recommendation_status=previous_item.recommendation_status if previous_item and previous_item.recommendation_status in {"shortlisted", "rejected"} else "recommended" if rank <= 20 else "needs_review",
            verification_status="field_verification_required",
            planning_notes=previous_item.planning_notes if previous_item else None,
            reasons=_explanations(poi, item["distance"], item["road_km"], item["activity_count"], bool(dataset), item["gap"]),
            pending_verification=PENDING_VERIFICATION,
        ))
    for previous_item in previous_candidates:
        if previous_item.source_type != "officer_manual" and previous_item.source_object_id in generated_sources:
            continue
        values = {column.name: getattr(previous_item, column.name)
                  for column in ProjectGisCandidate.__table__.columns
                  if column.name not in {"id", "candidate_id", "analysis_id", "project_id", "created_at"}}
        values["is_active"] = previous_item.source_type == "officer_manual"
        db.add(ProjectGisCandidate(
            **values, analysis_id=analysis.id, project_id=project.id,
            candidate_id=f"P{project.id}-GIS{number}-CARRY-{previous_item.id}",
        ))
    db.add(AuditEvent(actor_officer_id=officer_id, project_id=project.id, event_type="GIS_ANALYSIS_CREATED",
                      event_metadata={"analysis_id": analysis.analysis_id, "candidate_count": summary["candidate_locations"]}))
    await db.commit()
    await db.refresh(analysis)
    return analysis


async def refresh_candidates(db: AsyncSession, project: Project, analysis: ProjectGisAnalysis,
                             officer_id: int) -> dict:
    """Retry POIs and update only candidate rows for the latest saved GIS analysis."""
    boundary = shape(analysis.boundary_geojson["features"][0]["geometry"])
    existing = (await db.execute(select(ProjectGisCandidate).where(
        ProjectGisCandidate.analysis_id == analysis.id))).scalars().all()
    manual_count = sum(item.source_type == "officer_manual" for item in existing)
    shortlisted_before = {item.id for item in existing if item.recommendation_status == "shortlisted"}
    previous_refresh = analysis.source_metadata.get("candidate_refreshed_at")
    recently_refreshed = False
    if previous_refresh:
        try:
            recent_at = datetime.fromisoformat(previous_refresh.replace("Z", "+00:00"))
            recently_refreshed = (datetime.now(timezone.utc) - recent_at.astimezone(timezone.utc)).total_seconds() < REFRESH_COOLDOWN_SECONDS
        except ValueError:
            pass
    if recently_refreshed and analysis.source_metadata.get("data_status") == "osm_snapshot_unavailable":
        status = candidate_generation_status("osm_snapshot_unavailable", 0, 0)
        status["message"] += " Please wait one minute before retrying the OSM service."
        return {**status, "snapshot_id": None, "retrieved_at": None,
                "shortlisted_preserved": len(shortlisted_before), "manual_preserved": manual_count,
                "stale_count": sum(not item.is_active for item in existing)}
    snapshot, osm_status, snapshot_id = await project_osm_snapshot(
        db, project, analysis.boundary_geojson, boundary, refresh=not recently_refreshed)
    if osm_status == "osm_snapshot_unavailable":
        status = candidate_generation_status(osm_status, 0, 0)
        status["message"] += " Existing officer decisions and manual sites were retained."
        metadata = dict(analysis.source_metadata)
        metadata.update(data_status=osm_status, candidate_generation=status,
                        candidate_refreshed_at=datetime.now(timezone.utc).isoformat())
        analysis.source_metadata = metadata
        db.add(AuditEvent(actor_officer_id=officer_id, project_id=project.id,
                          event_type="GIS_CANDIDATE_REFRESH_UNAVAILABLE",
                          event_metadata={"analysis_id": analysis.analysis_id}))
        await db.commit()
        return {**status, "snapshot_id": None, "retrieved_at": None,
                "shortlisted_preserved": len(shortlisted_before), "manual_preserved": manual_count,
                "stale_count": sum(not item.is_active for item in existing)}

    inside_chargers, border_chargers = await charger_context(db, boundary)
    chargers = inside_chargers + border_chargers if analysis.algorithm_version == ALGORITHM_VERSION else inside_chargers
    cells = await cells_for_analysis(db, analysis.id)
    roads, road_tree = _road_index(snapshot)
    demand_score = cells[0]["estimated_demand_score"] if cells else 0.0
    _, unique = _rank_candidates(snapshot["pois"], boundary, chargers, cells, roads, road_tree,
                                 h3.get_resolution(cells[0]["cell_id"]), demand_score, analysis.site_weights)
    by_source = {item.source_object_id: item for item in existing if item.source_object_id}
    seen = set()
    retrieved_at = snapshot["metadata"].get("retrieved_at")
    for rank, item in enumerate(unique[:50], start=1):
        poi = item["poi"]
        source_id = poi["osm_id"]
        seen.add(source_id)
        candidate = by_source.get(source_id)
        if candidate is None:
            candidate = ProjectGisCandidate(
                candidate_id=f"P{project.id}-GIS{analysis.version_number}-OSM-{source_id.replace('/', '-')}",
                analysis_id=analysis.id, project_id=project.id,
                source_type="OpenStreetMap", source_object_id=source_id,
                recommendation_status="recommended" if rank <= 20 else "needs_review",
                verification_status="field_verification_required", pending_verification=PENDING_VERIFICATION,
            )
            db.add(candidate)
        candidate.name = (poi.get("name") or f"{TYPE_LABELS.get(item['kind'], 'Mapped POI')} candidate (OSM {source_id})")[:240]
        candidate.latitude, candidate.longitude = item["point"]
        candidate.poi_type = item["kind"]
        candidate.road_access_score = item["road"]
        candidate.activity_score = item["activity"]
        candidate.demand_score = demand_score
        candidate.coverage_gap_score = item["gap"]
        candidate.separation_score = round(item["separation"], 2)
        candidate.suitability_score = item["score"]
        candidate.nearest_charger_distance_km = round(item["distance"], 2) if item["distance"] is not None else None
        candidate.reasons = _explanations(poi, item["distance"], item["road_km"],
                                          item["activity_count"], bool(analysis.vahan_dataset_id), item["gap"])
        candidate.snapshot_id = snapshot_id
        candidate.source_retrieved_at = retrieved_at
        candidate.source_last_seen_at = retrieved_at
        candidate.is_active = True
    for item in existing:
        if item.source_type == "OpenStreetMap" and item.source_object_id not in seen:
            item.is_active = False

    status = candidate_generation_status(osm_status, len(snapshot["pois"]), len(seen))
    metadata = dict(analysis.source_metadata)
    metadata.update(osm=snapshot["metadata"], data_status=osm_status,
                    poi_snapshot_id=snapshot_id, candidate_generation=status,
                    candidate_refreshed_at=datetime.now(timezone.utc).isoformat())
    analysis.source_metadata = metadata
    analysis.osm_snapshot_at = retrieved_at or analysis.osm_snapshot_at
    summary = dict(analysis.summary)
    summary.update(candidate_locations=len(seen), mapped_pois=len(snapshot["pois"]),
                   road_segments=len(snapshot["roads"]))
    analysis.summary = summary
    db.add(AuditEvent(actor_officer_id=officer_id, project_id=project.id,
                      event_type="GIS_CANDIDATES_REFRESHED",
                      event_metadata={"analysis_id": analysis.analysis_id, "snapshot_id": snapshot_id,
                                      "candidate_count": len(seen)}))
    await db.commit()
    return {**status, "snapshot_id": snapshot_id, "retrieved_at": retrieved_at,
            "shortlisted_preserved": len(shortlisted_before), "manual_preserved": manual_count,
            "stale_count": sum(item.source_type == "OpenStreetMap" and not item.is_active for item in existing)}


async def cells_for_analysis(db: AsyncSession, analysis_id: int) -> list[dict]:
    rows = (await db.execute(select(ProjectGisCell).where(ProjectGisCell.analysis_id == analysis_id))).scalars().all()
    return [{"cell_id": row.cell_id, "center_lat": row.center_lat, "center_lon": row.center_lon,
             "geometry": row.geometry, "existing_charger_count": row.existing_charger_count,
             "nearest_charger_distance_km": row.nearest_charger_distance_km,
             "road_access_score": row.road_access_score, "poi_activity_score": row.poi_activity_score,
             "estimated_demand_score": row.estimated_demand_score,
             "coverage_gap_score": row.coverage_gap_score,
             "candidate_priority_score": row.candidate_priority_score} for row in rows]


async def candidates_for_analysis(db: AsyncSession, analysis_id: int) -> list[dict]:
    rows = (await db.execute(select(ProjectGisCandidate).where(ProjectGisCandidate.analysis_id == analysis_id)
                             .order_by(ProjectGisCandidate.is_active.desc(), ProjectGisCandidate.suitability_score.desc()))).scalars().all()
    return [candidate_dict(row) for row in rows]
