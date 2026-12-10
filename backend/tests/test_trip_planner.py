"""Comprehensive unit and integration tests for station matching, range-based dead zones, and EV trip planning."""
from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.db.ingest import seed_database_if_empty
from app.db.session import AsyncSessionLocal
from app.main import app
from app.models.trip import TripPlanRequest
from app.services.geocoding import clear_geocode_cache, geocode_places
from app.services.routing import RoutingError, clear_route_cache
from app.services.station_match import (
    _sample_route_points,
    load_stations_in_route_bbox,
    match_stations_along_route,
    normalize_connector_token,
)
from app.services.trip_planner import (
    ABSOLUTE_MIN_RESERVE_PCT,
    estimate_charge_minutes,
    evaluate_route,
    find_corridor,
    list_corridors,
    score_and_rank_routes,
    usable_range_km,
)


def make_request(**overrides) -> TripPlanRequest:
    payload = {
        "origin_name": "Bengaluru, Karnataka",
        "origin_lat": 12.9716,
        "origin_lon": 77.5946,
        "destination_name": "Mysuru, Karnataka",
        "destination_lat": 12.2958,
        "destination_lon": 76.6394,
        "vehicle_class": "4W",
        "vehicle_model": "Tata Nexon.ev 45",
        "battery_kwh": 45.0,
        "consumption_wh_per_km": 145.0,
        "vehicle_max_charge_kw": 60.0,
        "starting_soc_pct": 90.0,
        "reserve_pct": 15.0,
        "target_charge_pct": 85.0,
        "charger_preference": "ac_allowed",
        "connector_type": None,
        "min_power_kw": None,
        "prefer_higher_charger_count": True,
        "driving_style": "normal",
        "ac_on": False,
        "extra_load": False,
        "ambient_condition": "normal",
        "safety_factor_pct": 15.0,
        "max_detour_km": 5.0,
        "comfort_spacing_enabled": False,
        "preferred_stop_spacing_km": 55.0,
    }
    payload.update(overrides)
    return TripPlanRequest(**payload)


def make_route(route_id: str = "route-1", distance_km: float = 150.0, duration_min: float = 140.0):
    lat0, lon0 = 12.9716, 77.5946
    lat1, lon1 = 12.2958, 76.6394
    geometry = [
        (round(lat0 + (lat1 - lat0) * i / 9.0, 6), round(lon0 + (lon1 - lon0) * i / 9.0, 6))
        for i in range(10)
    ]
    return {
        "id": route_id,
        "summary": "NH 275 Expressway",
        "provider": "osrm",
        "distance_km": distance_km,
        "duration_min": duration_min,
        "geometry": geometry,
    }


def station_along_line(
    station_id: str,
    fraction: float,
    *,
    lat_offset: float = 0.0,
    charger_type: str = "DC fast",
    standards: list[str] | None = None,
    power_kw: float | None = 50.0,
    total_chargers: int = 2,
    supported_vehicle_classes: list[str] | None = None,
):
    lat0, lon0 = 12.9716, 77.5946
    lat1, lon1 = 12.2958, 76.6394
    return {
        "id": station_id,
        "name": f"Station {station_id}",
        "latitude": lat0 + (lat1 - lat0) * fraction + lat_offset,
        "longitude": lon0 + (lon1 - lon0) * fraction,
        "state": "Karnataka",
        "district": "Ramanagara",
        "operator": "BESCOM",
        "charger_type": charger_type,
        "standards": standards if standards is not None else ["CCS2"],
        "power_kw": power_kw,
        "total_chargers": total_chargers,
        "total_connectors": total_chargers,
        "supported_vehicle_classes": supported_vehicle_classes if supported_vehicle_classes is not None else ["4W"],
        "source": "BEE Directory",
        "snapshot_date": "2025-10-26",
        "status": "Directory record (live status unavailable)",
    }


def test_synthetic_polyline_segment_projection_geojson_and_coord_cleaning():
    # Two-vertex sparse straight segment (~200 km long in India: lat 16.0..17.8 along lon 74.0)
    geojson_coords = [[74.0, 16.0], [74.0, 17.8]]  # GeoJSON [lng, lat] order
    stations = [
        # ~1 km east of segment midpoint (far from both vertices, close to segment!)
        {"id": "near-1km", "latitude": "16.9", "longitude": "74.009", "standards": ["Combo"], "charger_type": "DC fast", "supported_vehicle_classes": ["4W"]},
        # ~20 km east of segment midpoint -> must NOT match
        {"id": "far-20km", "latitude": 16.9, "longitude": 74.19, "standards": ["CCS2"], "charger_type": "DC fast", "supported_vehicle_classes": ["4W"]},
        # Swapped [lon, lat] + unknown empty connectors -> must be cleaned and flagged unverified
        {"id": "swapped-unverified", "latitude": 74.01, "longitude": 16.5, "standards": [], "charger_type": "AC", "supported_vehicle_classes": []},
        # Zero / null invalid coordinates -> must be skipped and counted
        {"id": "zero-coord", "latitude": 0.0, "longitude": 0.0, "standards": ["CCS2"]},
        {"id": "null-coord", "latitude": None, "longitude": 74.0, "standards": ["CCS2"]},
    ]
    matched, debug = match_stations_along_route(
        stations,
        geojson_coords,
        max_detour_km=5.0,
        is_geojson=True,
        auto_expand_detour=False,
    )
    by_id = {m["id"]: m for m in matched}
    assert "near-1km" in by_id
    assert 0.5 <= by_id["near-1km"]["detour_km"] <= 1.5
    assert 80.0 <= by_id["near-1km"]["distance_along_route_km"] <= 120.0
    assert "CCS2" in by_id["near-1km"]["canonical_connectors"]
    assert "far-20km" not in by_id
    assert "swapped-unverified" in by_id
    assert by_id["swapped-unverified"]["unverified_connector"] is True
    assert by_id["swapped-unverified"]["matches_preference"] is True
    assert debug["invalid_coords_skipped"] == 2


def test_connector_normalization_and_permissive_vs_explicit_filtering():
    assert normalize_connector_token("CCS") == "CCS2"
    assert normalize_connector_token("Combo") == "CCS2"
    assert normalize_connector_token("Type 2") == "TYPE2"
    assert normalize_connector_token("TYPE2_AC") == "TYPE2"
    assert normalize_connector_token("GB/T") == "GBT"
    assert normalize_connector_token("BHARAT_AC001") == "AC001"

    route = make_route(distance_km=150.0)
    stations = [
        station_along_line("ccs-site", 0.3, lat_offset=0.004, standards=["CCS2"], charger_type="DC fast"),
        station_along_line("type2-site", 0.5, lat_offset=0.004, standards=["TYPE2_AC"], charger_type="AC"),
        station_along_line("empty-conn", 0.7, lat_offset=0.004, standards=[], charger_type="AC"),
    ]
    # Explicit CCS2 filter: includes CCS2 AND empty/unverified connector, excludes known-different TYPE2_AC
    matched, _ = match_stations_along_route(
        stations,
        route["geometry"],
        route_distance_km=150.0,
        max_detour_km=5.0,
        charger_preference="ac_allowed",
        connector_type="CCS2",
    )
    usable = {s["id"]: s for s in matched if s["matches_preference"]}
    assert "ccs-site" in usable
    assert "empty-conn" in usable
    assert "type2-site" not in usable


def test_auto_10km_fallback_activates_on_uncovered_stretch():
    route = make_route(distance_km=150.0)
    stations = [
        # 7.5 km off route (outside 5 km limit, inside 10 km fallback)
        station_along_line("fallback-7km", 0.5, lat_offset=0.068, standards=["CCS2"]),
    ]
    matched, debug = match_stations_along_route(
        stations,
        route["geometry"],
        route_distance_km=150.0,
        max_detour_km=5.0,
        auto_expand_detour=True,
    )
    assert len(matched) == 1
    assert matched[0]["detour_fallback"] is True
    assert debug["auto_fallback_added"] == 1


def test_mumbai_pune_kolhapur_belagavi_real_db_integration():
    async def run():
        await seed_database_if_empty()
        # Representative highway polyline passing Mumbai -> Pune -> Satara -> Kolhapur -> Belagavi
        corridor_poly = [
            (19.0760, 72.8777),  # Mumbai
            (18.5204, 73.8567),  # Pune
            (17.6805, 74.0183),  # Satara
            (16.7050, 74.2433),  # Kolhapur
            (15.8497, 74.4977),  # Belagavi
        ]
        async with AsyncSessionLocal() as db:
            bbox_stations, total_db = await load_stations_in_route_bbox(db, corridor_poly, 5.0)
        if total_db == 0:
            pytest.skip("Database has no seeded stations")
        matched, debug = match_stations_along_route(
            bbox_stations,
            corridor_poly,
            route_distance_km=485.0,
            max_detour_km=5.0,
            charger_preference="ac_allowed",
            total_stations_in_db=total_db,
        )
        assert total_db >= 6000
        assert len(matched) >= 40
        assert debug["inside_route_bbox"] >= len(matched)

        # 35 kWh EV (~142 km leg range): reports exact evidence-backed blocking gap (not 0-485)
        req_35 = make_request(
            origin_name="Mumbai",
            origin_lat=19.0760,
            origin_lon=72.8777,
            destination_name="Belagavi",
            destination_lat=15.8497,
            destination_lon=74.4977,
            battery_kwh=35.0,
            consumption_wh_per_km=150.0,
            starting_soc_pct=90.0,
            reserve_pct=15.0,
            target_charge_pct=85.0,
            safety_factor_pct=15.0,
        )
        plan_35 = evaluate_route(
            req_35,
            {"id": "route-1", "summary": "NH48", "provider": "osrm", "distance_km": 485.0, "duration_min": 460.0, "geometry": corridor_poly},
            matched,
            match_debug=debug,
        )
        assert plan_35["no_station_data_matched"] is False
        assert plan_35["blocking_gap"] is not None
        assert plan_35["blocking_gap"]["from_km"] > 0
        assert plan_35["blocking_gap"]["to_km"] < 485.0

        # 80 kWh EV (~325 km leg range): crosses the Pune-Sangli gap and finishes feasible with stops
        req_80 = make_request(
            origin_name="Mumbai",
            origin_lat=19.0760,
            origin_lon=72.8777,
            destination_name="Belagavi",
            destination_lat=15.8497,
            destination_lon=74.4977,
            battery_kwh=80.0,
            consumption_wh_per_km=150.0,
            starting_soc_pct=90.0,
            reserve_pct=15.0,
            target_charge_pct=85.0,
            safety_factor_pct=15.0,
        )
        plan_80 = evaluate_route(
            req_80,
            {"id": "route-1", "summary": "NH48", "provider": "osrm", "distance_km": 485.0, "duration_min": 460.0, "geometry": corridor_poly},
            matched,
            match_debug=debug,
        )
        assert plan_80["feasible"] is True
        assert len(plan_80["stops"]) >= 1

    asyncio.run(run())


def test_direct_feasible_trip_skips_unnecessary_stops():
    req = make_request(battery_kwh=45.0, starting_soc_pct=90.0, reserve_pct=15.0, consumption_wh_per_km=145.0, safety_factor_pct=15.0)
    route = make_route(distance_km=140.0, duration_min=135.0)
    stations = [
        station_along_line("s1", 0.35),
        station_along_line("s2", 0.7),
    ]
    matched, debug = match_stations_along_route(stations, route["geometry"], route_distance_km=route["distance_km"])
    result = evaluate_route(req, route, matched, match_debug=debug)
    assert result["feasible"] is True
    assert result["stops"] == []
    assert result["estimated_arrival_soc_pct"] >= 15.0


def test_range_based_dead_zones_and_tight_stretches_with_clamped_display():
    # Vehicle: 30 kWh, 150 Wh/km, safety 15% -> 172.5 Wh/km.
    # target 85% -> reserve 15% (70% window) -> full_leg_range = 30 * 0.70 / 0.1725 = 121.74 km.
    # 70% threshold = 85.2 km.
    req = make_request(
        battery_kwh=30.0,
        consumption_wh_per_km=150.0,
        safety_factor_pct=15.0,
        starting_soc_pct=90.0,
        reserve_pct=15.0,
        target_charge_pct=85.0,
    )
    assert round(usable_range_km(30.0, 85.0, 15.0, 172.5), 1) == 121.7

    # 300 km route:
    # - s1 at 70 km -> gap 0..70 (70 km <= 70% of 130.4 km first-leg range -> OK)
    # - s2 at 175 km -> gap 70..175 (105 km: 70%..100% of 121.7 km -> TIGHT)
    # - dest at 300 km -> gap 175..300 (125 km > 121.7 km -> DEAD ZONE)
    route = make_route(distance_km=300.0, duration_min=280.0)
    stations = [
        station_along_line("s1", 70.0 / 300.0),
        station_along_line("s2", 175.0 / 300.0),
    ]
    matched, debug = match_stations_along_route(stations, route["geometry"], route_distance_km=300.0)
    result = evaluate_route(req, route, matched, match_debug=debug)

    severities = {dz["severity"]: dz for dz in result["dead_zones"]}
    assert "tight" in severities
    assert "dead_zone" in severities
    for dz in result["dead_zones"]:
        if dz["min_entry_soc_pct"] is not None:
            assert dz["min_entry_soc_pct"] <= 100.0
        assert dz["recommended_charge_to_pct"] <= req.target_charge_pct

    # Extreme 500 km gap must clamp display and never show >100%
    long_route = make_route(distance_km=500.0, duration_min=450.0)
    s_early = station_along_line("s-early", 0.05)
    m_long, dbg_long = match_stations_along_route([s_early], long_route["geometry"], route_distance_km=500.0)
    res_long = evaluate_route(req, long_route, m_long, match_debug=dbg_long)
    dz_big = res_long["dead_zones"][0]
    assert dz_big["min_entry_soc_pct"] is None
    assert dz_big["required_soc_display"] == "Not reachable on one charge"
    assert dz_big["recommended_charge_to_pct"] <= req.target_charge_pct
    assert res_long["blocking_gap"] is not None
    assert res_long["blocking_gap"]["min_battery_kwh_needed"] > 30.0


def test_zero_matched_stations_reports_no_charger_data_without_fake_dead_zone():
    req = make_request(battery_kwh=20.0, consumption_wh_per_km=200.0, starting_soc_pct=80.0)
    route = make_route(distance_km=200.0)
    result = evaluate_route(req, route, [], match_debug={
        "total_stations_in_db": 6544, "invalid_coords_skipped": 0, "inside_route_bbox": 0,
        "within_detour": 0, "after_connector_filter": 0, "after_min_power_filter": 0,
        "after_status_filter": 0, "auto_fallback_added": 0,
    })
    assert result["no_station_data_matched"] is True
    assert result["dead_zones"] == []
    assert result["feasible"] is False
    assert "No charger data matched" in (result["infeasible_reason"] or "")


def test_min_reserve_floor_of_10_pct_always_enforced():
    req = make_request(reserve_pct=3.0, starting_soc_pct=80.0)
    route = make_route(distance_km=120.0)
    result = evaluate_route(req, route, [])
    assert result["effective_reserve_pct"] == ABSOLUTE_MIN_RESERVE_PCT
    assert any("10%" in w for w in result["warnings"])


def test_charge_taper_above_80_pct_increases_time():
    t_low, _ = estimate_charge_minutes(50.0, 60.0, 80.0, 30.0, "DC fast", "4W", 60.0)
    t_high, _ = estimate_charge_minutes(50.0, 80.0, 100.0, 30.0, "DC fast", "4W", 60.0)
    assert t_high > t_low


def test_route_ranking_picks_exactly_one_recommended():
    req = make_request()
    r1 = evaluate_route(req, make_route("r1", distance_km=145.0, duration_min=130.0), [])
    r2 = evaluate_route(req, make_route("r2", distance_km=165.0, duration_min=170.0), [])
    ranked = score_and_rank_routes([r2, r1])
    assert sum(1 for r in ranked if r["recommended"]) == 1
    assert ranked[0]["id"] == "r1"
    assert "Recommended" in ranked[0]["badges"]


def test_input_validation_errors():
    with pytest.raises(ValidationError):
        make_request(starting_soc_pct=15.0, reserve_pct=15.0)
    with pytest.raises(ValidationError):
        make_request(target_charge_pct=10.0, reserve_pct=15.0)
    with pytest.raises(ValidationError):
        make_request(battery_kwh=0.0)
    with pytest.raises(ValidationError):
        make_request(destination_lat=12.9716, destination_lon=77.5946, destination_name="Bengaluru, Karnataka")


def test_geocode_caching_and_endpoint_validation():
    clear_geocode_cache()
    fake_payload = [
        {
            "place_id": 101,
            "lat": "12.9716",
            "lon": "77.5946",
            "name": "Bengaluru",
            "display_name": "Bengaluru, Bengaluru Urban, Karnataka, India",
            "type": "city",
            "address": {"city": "Bengaluru", "state_district": "Bengaluru Urban", "state": "Karnataka"},
        }
    ]

    class FakeResponse:
        status_code = 200
        def raise_for_status(self): return None
        def json(self): return fake_payload

    mock_get = AsyncMock(return_value=FakeResponse())
    with patch("app.services.geocoding.httpx.AsyncClient.get", mock_get):
        first = asyncio.run(geocode_places("Bengaluru", limit=5))
        second = asyncio.run(geocode_places("bengaluru", limit=5))
    assert len(first) == 1
    assert first[0]["short_name"] == "Bengaluru, Bengaluru Urban, Karnataka"
    assert second == first
    assert mock_get.await_count == 1

    with TestClient(app) as client:
        bad = client.get("/api/v1/geocode?q=ab")
        assert bad.status_code == 422


def test_trip_plan_endpoint_mocked_routing_and_error_handling():
    clear_route_cache()
    mock_routes = [
        make_route("route-1", distance_km=144.0, duration_min=135.0),
        make_route("route-2", distance_km=160.0, duration_min=165.0),
    ]
    payload = make_request().model_dump()
    with patch("app.routers.trip.fetch_road_routes", AsyncMock(return_value=mock_routes)):
        with TestClient(app) as client:
            resp = client.post("/api/v1/trip/plan", json=payload)
    assert resp.status_code == 200
    body = resp.json()
    assert body["success"] is True
    assert len(body["data"]["routes"]) == 2
    assert sum(1 for r in body["data"]["routes"] if r["recommended"]) == 1

    with patch("app.routers.trip.fetch_road_routes", AsyncMock(side_effect=RoutingError("OSRM offline", status_code=503))):
        with TestClient(app) as client:
            fail_resp = client.post("/api/v1/trip/plan", json=payload)
    assert fail_resp.status_code == 503
    assert "OSRM offline" in fail_resp.json()["detail"]


def test_quick_corridors_still_available():
    corridors = list_corridors()
    assert len(corridors) >= 5
    assert find_corridor("bengaluru-mysuru") is not None
    assert find_corridor("missing") is None


def test_sample_route_points_covers_endpoints():
    route = make_route(distance_km=480.0)
    samples = _sample_route_points(route["geometry"], interval_km=45.0, max_points=16)
    assert samples[0] == route["geometry"][0]
    assert samples[-1] == route["geometry"][-1]
    assert 2 <= len(samples) <= 16
