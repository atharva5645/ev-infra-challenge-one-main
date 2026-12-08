"""Candidate-only refresh, real-source fallback and preservation contracts."""
import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from unittest.mock import patch

import httpx
import pytest
from sqlalchemy import inspect, text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import StaticPool

from app.services import gis_osm
from app.services.gis_geography import load_osm_snapshot, resolve_project_boundary
from app.services.gis_osm import empty_snapshot
from migrations import phase31_candidate_reliability
from test_auth_projects import client, headers, project_input


def test_primary_retry_then_alternate(monkeypatch):
    calls = []

    async def overpass(_client, _query, endpoint=gis_osm.OVERPASS_URL):
        calls.append(endpoint)
        if endpoint != "https://alternate.example/api":
            raise httpx.ConnectError("temporary outage")
        return {"elements": []}

    async def no_wait(_seconds):
        return None

    monkeypatch.setattr(gis_osm, "OVERPASS_ALTERNATE_URL", "https://alternate.example/api")
    with patch("app.services.gis_osm._overpass", side_effect=overpass), patch("app.services.gis_osm.asyncio.sleep", side_effect=no_wait):
        result, endpoint = asyncio.run(gis_osm._fetch_with_retry(None, "test query"))
    assert result == {"elements": []}
    assert endpoint == "https://alternate.example/api"
    assert calls == [gis_osm.OVERPASS_URL, gis_osm.OVERPASS_URL, endpoint]


def test_live_outage_reuses_valid_file_snapshot_and_marks_stale(tmp_path, monkeypatch):
    from types import SimpleNamespace
    boundary_file, polygon = resolve_project_boundary(SimpleNamespace(
        geography_type="district", state="Karnataka", district="Bangalore"))
    point = polygon.representative_point()
    snapshot = empty_snapshot(boundary_file)
    snapshot["metadata"]["retrieved_at"] = datetime.now(timezone.utc).isoformat()
    snapshot["pois"] = [{"osm_id": "node/123", "latitude": point.y, "longitude": point.x,
                         "name": "Real cached OSM object", "amenity": "fuel"}]
    tmp_path.joinpath(f"{boundary_file['metadata']['shape_id']}.json").write_text(json.dumps(snapshot), encoding="utf-8")
    monkeypatch.setattr(gis_osm, "CACHE", tmp_path)
    monkeypatch.setattr(gis_osm, "OVERPASS_ALTERNATE_URL", "")

    async def outage(*_args, **_kwargs):
        raise httpx.ConnectError("outage")

    async def no_wait(_seconds):
        return None

    with patch("app.services.gis_osm._overpass", side_effect=outage), patch("app.services.gis_osm.asyncio.sleep", side_effect=no_wait):
        result, status = asyncio.run(gis_osm.get_osm_snapshot(boundary_file, polygon, fetch=True, refresh=True))
    assert status == "cached_snapshot" and result["pois"][0]["osm_id"] == "node/123"
    snapshot["metadata"]["retrieved_at"] = (datetime.now(timezone.utc) - timedelta(days=40)).isoformat()
    assert gis_osm._cache_status(snapshot) == "stale_snapshot"


def test_additive_candidate_migration_from_older_table_is_idempotent(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
    monkeypatch.setattr(phase31_candidate_reliability, "engine", engine)

    async def run():
        async with engine.begin() as connection:
            await connection.execute(text("CREATE TABLE project_gis_candidates (id INTEGER PRIMARY KEY)"))
        await phase31_candidate_reliability.migrate()
        await phase31_candidate_reliability.migrate()
        async with engine.begin() as connection:
            columns = await connection.run_sync(lambda sync: {item["name"] for item in inspect(sync).get_columns("project_gis_candidates")})
            tables = await connection.run_sync(lambda sync: set(inspect(sync).get_table_names()))
        await engine.dispose()
        return columns, tables

    columns, tables = asyncio.run(run())
    assert set(phase31_candidate_reliability.COLUMNS).issubset(columns)
    assert "project_gis_poi_snapshots" in tables


def test_candidate_refresh_preserves_decisions_and_only_updates_candidates(client):
    http, _ = client
    project_id = http.post("/api/v1/projects", json=project_input(), headers=headers("a")).json()["data"]["id"]
    base = f"/api/v1/projects/{project_id}"
    assert http.post(f"{base}/gis/analyze", json={}, headers=headers("a")).status_code == 201
    before_project = http.get(base, headers=headers("a")).json()["data"]
    before_vahan = http.get(f"{base}/vahan/summary", headers=headers("a")).json()["data"]["dataset"]
    before_gaps = http.get(f"{base}/gis/gaps", headers=headers("a")).json()["data"]["cells"]
    initial = http.get(f"{base}/candidates", headers=headers("a")).json()["data"]["candidates"]
    shortlisted_id = initial[0]["candidate_id"]
    assert http.patch(f"{base}/candidates/{shortlisted_id}", json={
        "recommendation_status": "shortlisted", "planning_notes": "Keep this site"
    }, headers=headers("a")).status_code == 200
    manual = http.post(f"{base}/candidates/manual", json={
        "name": "Officer visit point", "latitude": 15.85, "longitude": 74.50,
        "planning_notes": "Field survey pending"
    }, headers=headers("a"))
    assert manual.status_code == 201, manual.text

    source_poi = next(poi for poi in load_osm_snapshot()["pois"] if poi["osm_id"] == initial[1]["source_object_id"])
    mapped = deepcopy(load_osm_snapshot())
    mapped["pois"] = [source_poi, source_poi]  # Duplicate source IDs must not duplicate rows.
    mapped["metadata"]["retrieved_at"] = datetime.now(timezone.utc).isoformat()

    async def refreshed(*_args, **_kwargs):
        return mapped, "fetched_snapshot"

    with patch("app.services.project_gis.get_osm_snapshot", side_effect=refreshed):
        response = http.post(f"{base}/gis/candidates/refresh", headers=headers("a"))
        again = http.post(f"{base}/gis/candidates/refresh", headers=headers("a"))
    assert response.status_code == 200, response.text
    assert again.status_code == 200, again.text
    assert response.json()["data"]["poi_source_status"] == "live"
    after = http.get(f"{base}/candidates", headers=headers("a")).json()["data"]["candidates"]
    assert len(after) == len(initial) + 1  # The manual point is the only additional row.
    shortlisted = next(item for item in after if item["candidate_id"] == shortlisted_id)
    assert shortlisted["recommendation_status"] == "shortlisted"
    assert shortlisted["planning_notes"] == "Keep this site"
    assert shortlisted["is_active"] is False
    assert any(item["source_type"] == "officer_manual" and item["is_active"] for item in after)
    assert sum(item["is_active"] and item["source_type"] == "OpenStreetMap" for item in after) == 1
    assert all(item["snapshot_id"] and item["source_retrieved_at"] for item in after if item["is_active"] and item["source_type"] == "OpenStreetMap")
    assert http.get(base, headers=headers("a")).json()["data"] == before_project
    assert http.get(f"{base}/vahan/summary", headers=headers("a")).json()["data"]["dataset"] == before_vahan
    assert http.get(f"{base}/gis/gaps", headers=headers("a")).json()["data"]["cells"] == before_gaps
    status = http.get(f"{base}/gis/source-status", headers=headers("a")).json()["data"]
    assert status["osm_pois"]["status"] == "cached" and status["candidates"]["count"] == 1
    assert http.post(f"{base}/gis/candidates/refresh", headers=headers("b")).status_code == 404
    assert http.get(f"{base}/gis/source-status", headers=headers("b")).status_code == 404


def test_new_gis_version_carries_shortlist_and_manual_without_fabricating_sites(client):
    http, _ = client
    project_id = http.post("/api/v1/projects", json=project_input(), headers=headers("a")).json()["data"]["id"]
    base = f"/api/v1/projects/{project_id}"
    assert http.post(f"{base}/gis/analyze", json={}, headers=headers("a")).status_code == 201
    first = http.get(f"{base}/candidates", headers=headers("a")).json()["data"]["candidates"]
    assert http.patch(f"{base}/candidates/{first[0]['candidate_id']}", json={
        "recommendation_status": "shortlisted", "planning_notes": "Officer approved for survey"
    }, headers=headers("a")).status_code == 200
    assert http.post(f"{base}/candidates/manual", json={
        "name": "Manual planning point", "latitude": 15.85, "longitude": 74.50
    }, headers=headers("a")).status_code == 201
    next_run = http.post(f"{base}/gis/analyze", json={}, headers=headers("a"))
    assert next_run.status_code == 201, next_run.text
    second = http.get(f"{base}/candidates", headers=headers("a")).json()["data"]["candidates"]
    shortlisted = next(item for item in second if item["source_object_id"] == first[0]["source_object_id"])
    assert shortlisted["recommendation_status"] == "shortlisted"
    assert shortlisted["planning_notes"] == "Officer approved for survey"
    assert any(item["source_type"] == "officer_manual" and item["is_active"] for item in second)
    assert http.get(f"{base}/candidates?version=1", headers=headers("a")).json()["data"]["candidates"]


def test_manual_candidate_can_be_removed_only_from_latest_analysis(client):
    http, _ = client
    project_id = http.post("/api/v1/projects", json=project_input(), headers=headers("a")).json()["data"]["id"]
    base = f"/api/v1/projects/{project_id}"
    assert http.post(f"{base}/gis/analyze", json={}, headers=headers("a")).status_code == 201
    created = http.post(f"{base}/candidates/manual", json={
        "name": "Officer survey point", "latitude": 15.85, "longitude": 74.50,
    }, headers=headers("a"))
    assert created.status_code == 201, created.text
    historical_id = created.json()["data"]["candidate_id"]
    assert http.post(f"{base}/gis/analyze", json={}, headers=headers("a")).status_code == 201
    latest = http.get(f"{base}/candidates", headers=headers("a")).json()["data"]["candidates"]
    current_id = next(item["candidate_id"] for item in latest if item["source_type"] == "officer_manual")
    generated_id = next(item["candidate_id"] for item in latest if item["source_type"] != "officer_manual")

    assert http.delete(f"{base}/candidates/{historical_id}", headers=headers("a")).status_code == 409
    assert http.delete(f"{base}/candidates/{generated_id}", headers=headers("a")).status_code == 409
    assert http.delete(f"{base}/candidates/{current_id}", headers=headers("b")).status_code == 404
    removed = http.delete(f"{base}/candidates/{current_id}", headers=headers("a"))
    assert removed.status_code == 200, removed.text
    assert removed.json()["data"]["candidate_id"] == current_id
    assert http.delete(f"{base}/candidates/{current_id}", headers=headers("a")).status_code == 404
    assert all(item["candidate_id"] != current_id for item in http.get(f"{base}/candidates", headers=headers("a")).json()["data"]["candidates"])
    assert any(item["candidate_id"] == historical_id for item in http.get(f"{base}/candidates?version=1", headers=headers("a")).json()["data"]["candidates"])

    replacement = http.post(f"{base}/candidates/manual", json={
        "name": "Replacement survey point", "latitude": 15.85, "longitude": 74.50,
    }, headers=headers("a"))
    assert replacement.status_code == 201, replacement.text
    assert replacement.json()["data"]["candidate_id"] != current_id


def test_refresh_uses_database_snapshot_when_live_and_file_sources_fail(client):
    http, _ = client
    project_id = http.post("/api/v1/projects", json=project_input(), headers=headers("a")).json()["data"]["id"]
    base = f"/api/v1/projects/{project_id}"
    created = http.post(f"{base}/gis/analyze", json={}, headers=headers("a"))
    assert created.status_code == 201, created.text
    boundary_file, _ = resolve_project_boundary(type("Project", (), {
        "geography_type": "district", "state": "Karnataka", "district": "Belagavi"})())

    async def unavailable(*_args, **_kwargs):
        return empty_snapshot(boundary_file), "osm_snapshot_unavailable"

    with patch("app.services.project_gis.get_osm_snapshot", side_effect=unavailable):
        response = http.post(f"{base}/gis/candidates/refresh", headers=headers("a"))
    assert response.status_code == 200, response.text
    assert response.json()["data"]["poi_source_status"] == "cached"
    assert response.json()["data"]["candidate_count"] > 0
    assert http.get(f"{base}/gis/layers", headers=headers("a")).json()["data"]["pois"]


def test_unavailable_refresh_keeps_zero_candidates_and_no_fake_points(client):
    http, _ = client
    project = {**project_input(), "district": "Bangalore"}
    project_id = http.post("/api/v1/projects", json=project, headers=headers("a")).json()["data"]["id"]
    base = f"/api/v1/projects/{project_id}"
    boundary_file, _ = resolve_project_boundary(type("Project", (), {"geography_type": "district", "state": "Karnataka", "district": "Bangalore"})())

    async def unavailable(*_args, **_kwargs):
        return empty_snapshot(boundary_file, "OSM temporarily unavailable"), "osm_snapshot_unavailable"

    with patch("app.services.project_gis.get_osm_snapshot", side_effect=unavailable):
        created = http.post(f"{base}/gis/analyze", json={}, headers=headers("a"))
        refreshed = http.post(f"{base}/gis/candidates/refresh", headers=headers("a"))
    assert created.status_code == 201, created.text
    assert refreshed.status_code == 200, refreshed.text
    assert refreshed.json()["data"]["candidate_generation_status"] == "unavailable"
    assert refreshed.json()["data"]["candidate_count"] == 0
    assert http.get(f"{base}/candidates", headers=headers("a")).json()["data"]["candidates"] == []
    assert http.get(f"{base}/gis/layers", headers=headers("a")).status_code == 200
    status = http.get(f"{base}/gis/source-status", headers=headers("a")).json()["data"]
    assert status["osm_pois"]["status"] == "unavailable"
    assert status["known_chargers"]["count"] >= 0
