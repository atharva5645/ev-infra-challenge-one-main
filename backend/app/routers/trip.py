"""API router for geocoding, quick-example corridors, and road-accurate EV trip planning."""
from __future__ import annotations

from datetime import datetime, timezone
import os
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.models.explainability import BEE_DATA_SOURCE, DataSourceItem, ExplainabilityMeta
from app.models.trip import (
    GeocodeResponse,
    TripCorridorsResponse,
    TripPlanRequest,
    TripPlanResponse,
)
from app.services.geocoding import GeocodingError, geocode_places
from app.services.routing import RoutingError, fetch_road_routes
from app.services.station_match import (
    load_stations_in_route_bbox,
    match_stations_along_route,
    sync_route_stations_from_upstream,
)
from app.services.trip_planner import evaluate_route, list_corridors, score_and_rank_routes


router = APIRouter(prefix="/api/v1", tags=["trip planning"])


@router.get("/geocode", response_model=GeocodeResponse)
async def geocode(
    q: str = Query(min_length=3, max_length=120, description="Place search query restricted to India"),
    limit: int = Query(default=5, ge=1, le=8),
) -> dict[str, Any]:
    try:
        results = await geocode_places(q, limit=limit)
    except GeocodingError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return {
        "success": True,
        "data": results,
        "meta": {
            "provider": os.getenv("GEOCODER_PROVIDER", "nominatim"),
            "country_scope": "IN",
            "count": len(results),
        },
    }


@router.get("/trip/corridors", response_model=TripCorridorsResponse)
async def trip_corridors() -> dict[str, Any]:
    """Return quick-example Indian highway pairs to prefill FROM/TO inputs."""
    return {
        "success": True,
        "data": list_corridors(),
        "meta": ExplainabilityMeta(
            data_sources=[
                BEE_DATA_SOURCE,
                DataSourceItem(name="Quick-example Indian city pairs", type="derived_calculation"),
            ],
            assumptions_used=["Quick-example pairs prefill origin and destination coordinates for road routing."],
            generated_at=datetime.now(timezone.utc).isoformat(),
        ),
    }


@router.post("/trip/plan", response_model=TripPlanResponse)
async def plan_trip(
    request: TripPlanRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    try:
        road_routes = await fetch_road_routes(
            request.origin_lat,
            request.origin_lon,
            request.destination_lat,
            request.destination_lon,
        )
    except RoutingError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    include_debug = os.getenv("ENV", "").strip().lower() != "production"
    evaluated: list[dict[str, Any]] = []
    for route in road_routes:
        await sync_route_stations_from_upstream(
            db,
            route["geometry"],
            vehicle_class=request.vehicle_class,
        )
        bbox_stations, total_db = await load_stations_in_route_bbox(db, route["geometry"], request.max_detour_km)
        matched, debug_counts = match_stations_along_route(
            bbox_stations,
            route["geometry"],
            route_distance_km=route["distance_km"],
            max_detour_km=request.max_detour_km,
            vehicle_class=request.vehicle_class,
            charger_preference=request.charger_preference,
            connector_type=request.connector_type,
            min_power_kw=request.min_power_kw,
            total_stations_in_db=total_db,
        )
        evaluated.append(
            evaluate_route(
                request,
                route,
                matched,
                match_debug=debug_counts if include_debug else None,
            )
        )

    ranked = score_and_rank_routes(evaluated)
    recommended = next((r for r in ranked if r["recommended"]), ranked[0])
    routing_provider = os.getenv("ROUTING_PROVIDER", "osrm").strip().lower()

    return {
        "success": True,
        "data": {
            "origin_name": request.origin_name,
            "destination_name": request.destination_name,
            "origin_lat": request.origin_lat,
            "origin_lon": request.origin_lon,
            "destination_lat": request.destination_lat,
            "destination_lon": request.destination_lon,
            "vehicle_class": request.vehicle_class,
            "vehicle_model": request.vehicle_model,
            "battery_kwh": request.battery_kwh,
            "consumption_wh_per_km": request.consumption_wh_per_km,
            "starting_soc_pct": request.starting_soc_pct,
            "reserve_pct": request.reserve_pct,
            "target_charge_pct": request.target_charge_pct,
            "recommended_route_id": recommended["id"],
            "routes": ranked,
        },
        "meta": {
            "routing_provider": routing_provider,
            "station_source": BEE_DATA_SOURCE.name,
            "snapshot_date": BEE_DATA_SOURCE.snapshot_date or "2025-10-26",
            "limitations": [
                "Station records come from the local BEE-attributed directory snapshot (26 Oct 2025); live plug occupancy and operational uptime are not available.",
                "Stations with missing connector labels are marked as unverified connector and included unless excluded by an explicit connector filter.",
                "Charging duration uses station kW (or 30 kW DC / 7.4 kW AC fallback when omitted), a vehicle charge ceiling, a 50% taper above 80% SoC, and 4 min stop overhead.",
                "Public OSRM/Nominatim endpoints are intended for development; use a hosted or keyed provider for production traffic.",
            ],
            "data_sources": [
                BEE_DATA_SOURCE,
                DataSourceItem(name=f"Road Routing ({routing_provider.upper()})", type="derived_calculation"),
            ],
            "assumptions_used": recommended.get("derate_notes", []) + [
                f"Absolute minimum SoC reserve floor enforced at 10% (configured reserve: {request.reserve_pct:.0f}%).",
                f"Dead zones and tight stretches are computed strictly from the vehicle's usable range (70% and 100% thresholds).",
                f"Stations matched within {request.max_detour_km:g} km (with automatic 10 km fallback on uncovered stretches).",
            ],
            "generated_at": datetime.now(timezone.utc).isoformat(),
        },
    }
