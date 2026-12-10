"""Phase 3 real-source boundary, scoring, access and persistence contracts."""
import asyncio
from unittest.mock import patch

import pytest
from shapely.geometry import LineString, box, shape
from sqlalchemy import inspect, select
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import StaticPool

from app.services.gis_geography import clipped_h3_cells, contains_point, load_boundary, load_osm_snapshot
from app.services.gis_geography import available_geographies, resolve_project_boundary
from app.services.gis_osm import empty_snapshot
from app.services import gis_osm
from app.services.gis_scoring import GAP_WEIGHTS, SITE_WEIGHTS, gap_score, haversine_km, nearby_charger_count, suitability_score
from app.services.project_gis import nearest_charger_km, split_charger_context
from migrations import phase3_gis_analysis
from migrations.phase1_private_workspace import version_table
from test_auth_projects import client, headers, project_input


def test_narrow_highway_corridor_gets_cells_along_its_length():
    corridor = LineString([(72.5714, 23.0225), (72.7850, 22.6916),
                           (72.9289, 22.5645), (73.1812, 22.3072)]).buffer(.008)
    cells = clipped_h3_cells(corridor, 6)
    assert len(cells) > 5
    assert min(lat for _, lat, _, _ in cells) < 22.4
    assert max(lat for _, lat, _, _ in cells) > 22.9
    assert all(shape(geometry).difference(corridor).area < 1e-12 for _, _, _, geometry in cells)


def test_chargers_across_border_are_separate_but_available_for_proximity():
    from types import SimpleNamespace

    boundary = box(0, 0, 1, 1)
    rows = [SimpleNamespace(charger_id=i, source_id=str(i), station_name=str(i),
                            source_name="directory", latitude=lat, longitude=lon)
            for i, lat, lon in [(1, .5, .5), (2, .5, 1.05), (3, .5, 1.4), (4, None, None)]]
    inside, outside = split_charger_context(rows, boundary)
    assert [item["id"] for item in inside] == ["1"]
    assert [item["id"] for item in outside] == ["2"]
    assert 5 < outside[0]["distance_to_boundary_km"] < 6
    assert nearest_charger_km((.5, .99), inside + outside) < 7
    assert nearest_charger_km((.5, .99), inside) > 50


def test_national_source_geographies_resolve_without_name_only_geometry():
    from types import SimpleNamespace

    states = available_geographies()
    assert len(states) == 36
    assert sum(len(state["districts"]) for state in states) == 734
    for state in states:
        for geography_type, district in [("state", None), *[("district", name) for name in state["districts"]]]:
            boundary_file, polygon = resolve_project_boundary(SimpleNamespace(
                geography_type=geography_type, state=state["name"], district=district))
            assert polygon.is_valid and polygon.area > 0
            assert boundary_file["metadata"]["source_boundary_name"] == (district or state["name"])
    for name in ("Karnataka", "Rajasthan", "Andaman and Nicobar Islands", "Puducherry"):
        boundary_file, polygon = resolve_project_boundary(SimpleNamespace(geography_type="state", state=name, district=None))
        assert polygon.is_valid and polygon.area > 0
        assert boundary_file["metadata"]["source_version"] == "gb80"
    bangalore, polygon = resolve_project_boundary(SimpleNamespace(geography_type="district", state="karnataka", district="banglore"))
    assert bangalore["features"][0]["properties"]["shapeName"] == "Bangalore"
    assert clipped_h3_cells(polygon, 6)
    yanam, _ = resolve_project_boundary(SimpleNamespace(geography_type="district", state="Puducherry", district="Yanam"))
    assert yanam["metadata"]["state"] == "Puducherry"
    for geography_type, state, district in (("state", "Chandigarh", None),
                                            ("state", "Lakshadweep", None),
                                            ("district", "Delhi", "North East"),
                                            ("district", "Puducherry", "Mahe")):
        _, polygon = resolve_project_boundary(SimpleNamespace(
            geography_type=geography_type, state=state, district=district))
        cells = clipped_h3_cells(polygon, 5 if geography_type == "state" else 6)
        assert cells
        assert all(contains_point(polygon, lat, lon) for _, lat, lon, _ in cells)
    with pytest.raises(ValueError, match="No validated district polygon"):
        resolve_project_boundary(SimpleNamespace(geography_type="district", state="Karnataka", district="Bengaluru South"))


def test_state_and_other_district_api_gap_analysis_without_invented_pois(client):
    http, _ = client
    catalog = http.get("/api/v1/gis/geographies", headers=headers("a"))
    assert catalog.status_code == 200 and len(catalog.json()["data"]) == 36

    async def unavailable(boundary_file, _boundary, **_kwargs):
        return empty_snapshot(boundary_file), "osm_snapshot_unavailable"

    for geography_type, district in (("state", None), ("district", "banglore")):
        project = {**project_input(), "geography_type": geography_type, "district": district}
        project_id = http.post("/api/v1/projects", json=project, headers=headers("a")).json()["data"]["id"]
        base = f"/api/v1/projects/{project_id}"
        with patch("app.services.project_gis.get_osm_snapshot", side_effect=unavailable):
            response = http.post(f"{base}/gis/analyze", json={}, headers=headers("a"))
        assert response.status_code == 201, response.text
        data = response.json()["data"]
        assert data["summary"]["gap_cells"] > 0
        assert data["summary"]["candidate_locations"] == 0
        assert data["source_metadata"]["data_status"] == "osm_snapshot_unavailable"
        assert data["source_metadata"]["charger_directory"]["border_context_km"] == 25
        assert "nearby_border_chargers" in data["summary"]
        layers = http.get(f"{base}/gis/layers", headers=headers("a")).json()["data"]
        assert "nearby_chargers" in layers and layers["border_context_km"] == 25
        assert layers["boundary"]["metadata"]["geography_type"] == geography_type
        assert layers["boundary"]["metadata"]["source_boundary_name"] == ("Karnataka" if district is None else "Bangalore")
        assert bool(layers["district_boundaries"]["features"]) == (geography_type == "state")
        if geography_type == "state":
            assert {item["properties"]["shapeName"] for item in layers["district_boundaries"]["features"]} == set(
                next(item["districts"] for item in catalog.json()["data"] if item["name"] == "Karnataka"))


@pytest.mark.parametrize("geography_type", ["city", "highway_corridor", "custom"])
def test_officer_defined_area_runs_gis_and_updates_map(client, geography_type):
    from types import SimpleNamespace

    http, _ = client
    project = {**project_input(), "geography_type": geography_type, "district": "Officer study area"}
    project_id = http.post("/api/v1/projects", json=project, headers=headers("a")).json()["data"]["id"]
    base = f"/api/v1/projects/{project_id}"
    state = http.get(f"{base}/gis/state-boundary", headers=headers("a"))
    assert state.status_code == 200
    _, state_polygon = resolve_project_boundary(SimpleNamespace(geography_type="state", state="Karnataka"))
    point = state_polygon.representative_point()

    def geometry(offset=0):
        lon, lat = point.x + offset, point.y
        return {"type": "Polygon", "coordinates": [[[lon-.02, lat-.02], [lon+.02, lat-.02],
                                                     [lon+.02, lat+.02], [lon-.02, lat+.02], [lon-.02, lat-.02]]]}

    assert http.post(f"{base}/gis/analyze", json={}, headers=headers("a")).status_code == 422
    assert http.put(f"{base}/gis/planning-boundary", json={"geometry": {"type": "Point", "coordinates": [point.x, point.y]}},
                    headers=headers("a")).status_code == 422
    lon, lat = point.x, point.y
    crossed_four_corners = {"type": "Polygon", "coordinates": [[
        [lon-.02, lat-.02], [lon+.02, lat+.02], [lon+.02, lat-.02],
        [lon-.02, lat+.02], [lon-.02, lat-.02]]]}
    corrected = http.put(f"{base}/gis/planning-boundary", json={"geometry": crossed_four_corners}, headers=headers("a"))
    assert corrected.status_code == 200, corrected.text
    assert shape(corrected.json()["data"]["planning_boundary_geojson"]).is_valid
    saved = http.put(f"{base}/gis/planning-boundary", json={"geometry": geometry()}, headers=headers("a"))
    assert saved.status_code == 200, saved.text
    assert saved.json()["data"]["planning_boundary_geojson"]["type"] == "Polygon"
    project_settings = saved.json()["data"]["settings"]
    project_settings["analysis"]["gap_weights"] = {
        "charger_scarcity": .5, "charger_distance": .2, "road_access": .2, "activity_demand": .1}
    preferences = http.patch(f"{base}/settings", json={"revision": saved.json()["data"]["revision"],
                                                       "settings": project_settings}, headers=headers("a"))
    assert preferences.status_code == 200, preferences.text

    async def unavailable(boundary_file, _boundary, **_kwargs):
        return empty_snapshot(boundary_file), "osm_snapshot_unavailable"

    with patch("app.services.project_gis.get_osm_snapshot", side_effect=unavailable):
        analysis = http.post(f"{base}/gis/analyze", json={}, headers=headers("a"))
    assert analysis.status_code == 201, analysis.text
    assert analysis.json()["data"]["gap_weights"] == project_settings["analysis"]["gap_weights"]
    layers = http.get(f"{base}/gis/layers", headers=headers("a")).json()["data"]
    assert layers["boundary"]["metadata"]["geography_type"] == geography_type
    assert layers["boundary"]["metadata"]["status"] == "officer_defined_not_field_surveyed"
    assert layers["district_boundaries"]["features"] == []
    first_shape = layers["boundary"]["metadata"]["shape_id"]
    saved = http.put(f"{base}/gis/planning-boundary", json={"geometry": geometry(.08)}, headers=headers("a"))
    assert saved.status_code == 200
    layers = http.get(f"{base}/gis/layers", headers=headers("a")).json()["data"]
    assert layers["analysis_geography_matches_project"] is False
    assert layers["boundary"]["metadata"]["shape_id"] != first_shape
    status = http.get(f"{base}/gis/source-status", headers=headers("a"))
    assert status.status_code == 200
    assert status.json()["data"]["boundary"]["status"] == "officer_defined_not_field_surveyed"


def test_on_demand_osm_cache_keeps_only_real_objects_inside_boundary(tmp_path, monkeypatch):
    from types import SimpleNamespace
    boundary_file, polygon = resolve_project_boundary(SimpleNamespace(
        geography_type="district", state="Karnataka", district="Bangalore"))
    point = polygon.representative_point()
    monkeypatch.setattr(gis_osm, "CACHE", tmp_path)

    async def mapped_objects(_client, query):
        if "out geom" in query:
            return {"elements": [{"type": "way", "id": 22, "tags": {"highway": "primary"},
                                  "geometry": [{"lat": point.y, "lon": point.x - .001},
                                               {"lat": point.y, "lon": point.x + .001}]},
                                {"type": "way", "id": 23, "geometry": [{"lat": point.y}, None]}]}
        return {"elements": [{"type": "node", "id": 11, "lat": point.y, "lon": point.x,
                              "tags": {"amenity": "fuel", "name": "Mapped station"}},
                             {"type": "node", "id": 12, "lat": 0, "lon": 0,
                              "tags": {"amenity": "fuel"}},
                             {"type": "node", "id": 13, "center": "bad"}, None]}

    async def run():
        first = await gis_osm.get_osm_snapshot(boundary_file, polygon, fetch=True)
        second = await gis_osm.get_osm_snapshot(boundary_file, polygon, fetch=False)
        return first, second

    with patch("app.services.gis_osm._overpass", side_effect=mapped_objects):
        (snapshot, status), (cached, cached_status) = asyncio.run(run())
    assert status == "fetched_snapshot" and cached_status == "cached_snapshot"
    assert [item["osm_id"] for item in snapshot["pois"]] == ["node/11"]
    assert snapshot["roads"][0]["osm_id"] == "way/22"
    assert cached["pois"] == snapshot["pois"]


def test_belagavi_boundary_and_clipped_h3_cells():
    boundary_file, polygon = load_boundary()
    assert boundary_file["features"][0]["properties"]["shapeName"] == "Belgaum"
    assert boundary_file["metadata"]["shape_id"] == "76128533B74319098136622"
    assert contains_point(polygon, 15.85, 74.50)
    cells = clipped_h3_cells(polygon, 6)
    assert len(cells) > 100
    for _, lat, lon, geometry in cells:
        assert contains_point(polygon, lat, lon)
        assert shape(geometry).difference(polygon).area < 1e-12


def test_real_pois_inside_boundary_and_score_bounds():
    _, polygon = load_boundary()
    snapshot = load_osm_snapshot()
    assert len(snapshot["pois"]) > 100 and len(snapshot["roads"]) > 100
    assert all(contains_point(polygon, item["latitude"], item["longitude"]) for item in snapshot["pois"])
    assert 0.9 < haversine_km((15.85, 74.5), (15.85, 74.51)) < 1.2
    assert nearest_charger_km((15.85, 74.5), [{"latitude": 15.85, "longitude": 74.51},
                                             {"latitude": 16.85, "longitude": 75.5}]) == pytest.approx(
        haversine_km((15.85, 74.5), (15.85, 74.51)))
    low = suitability_score(50, 80, 90, 10, 70, SITE_WEIGHTS)
    high_activity = {**SITE_WEIGHTS, "activity_center": .30, "demand_proxy": .15}
    high = suitability_score(50, 80, 90, 10, 70, high_activity)
    assert 0 <= low <= 100 and 0 <= high <= 100 and high < low
    assert 0 <= gap_score(0, 8, 80, 60, 50, GAP_WEIGHTS) <= 100
    nearby = nearby_charger_count((15.85, 74.5), [(15.85, 74.51), (16.85, 75.5)])
    assert nearby == 1
    assert gap_score(nearby, 1.1, 80, 60, 50, GAP_WEIGHTS) < gap_score(0, 1.1, 80, 60, 50, GAP_WEIGHTS)


def test_phase3_migration_is_idempotent(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
    monkeypatch.setattr(phase3_gis_analysis, "engine", engine)

    async def check():
        await phase3_gis_analysis.migrate()
        await phase3_gis_analysis.migrate()
        async with engine.begin() as connection:
            names = await connection.run_sync(lambda sync: set(inspect(sync).get_table_names()))
            versions = (await connection.execute(select(version_table.c.version))).scalars().all()
        await engine.dispose()
        return names, versions

    names, versions = asyncio.run(check())
    assert set(phase3_gis_analysis.NEW_TABLES).issubset(names)
    assert versions == [phase3_gis_analysis.VERSION]


def test_project_analysis_real_candidates_access_and_officer_actions(client):
    http, _ = client
    owner = http.post("/api/v1/projects", json=project_input(), headers=headers("a")).json()["data"]["id"]
    other = http.post("/api/v1/projects", json=project_input(), headers=headers("b")).json()["data"]["id"]
    base = f"/api/v1/projects/{owner}"
    assert http.get(f"{base}/gis/analysis", headers=headers("b")).status_code == 404
    response = http.post(f"{base}/gis/analyze", json={}, headers=headers("a"))
    assert response.status_code == 201, response.text
    analysis = response.json()["data"]
    assert analysis["version_number"] == 1
    assert analysis["summary"]["gap_cells"] > 100
    assert analysis["summary"]["candidate_locations"] > 0
    assert analysis["source_metadata"]["data_status"] == "cached_snapshot"
    gaps = http.get(f"{base}/gis/gaps", headers=headers("a")).json()["data"]["cells"]
    candidates = http.get(f"{base}/candidates", headers=headers("a")).json()["data"]["candidates"]
    assert len(gaps) == analysis["summary"]["gap_cells"]
    assert len(candidates) == analysis["summary"]["candidate_locations"]
    assert len({item["source_object_id"] for item in candidates}) == len(candidates)
    assert all(haversine_km((left["latitude"], left["longitude"]),
                            (right["latitude"], right["longitude"])) >= .5
               for index, left in enumerate(candidates) for right in candidates[index + 1:])
    _, polygon = load_boundary()
    osm_ids = {item["osm_id"] for item in load_osm_snapshot()["pois"]}
    for candidate in candidates:
        assert contains_point(polygon, candidate["latitude"], candidate["longitude"])
        assert candidate["source_object_id"] in osm_ids
        assert 0 <= candidate["suitability_score"] <= 100
        assert candidate["verification_status"] == "field_verification_required"
        assert "grid_capacity" not in candidate
        assert candidate["pending_verification"]
    cid = candidates[0]["candidate_id"]
    assert http.patch(f"{base}/candidates/{cid}", json={"recommendation_status": "rejected"}, headers=headers("b")).status_code == 404
    changed = http.patch(f"{base}/candidates/{cid}", json={"recommendation_status": "shortlisted", "planning_notes": "Inspect access"}, headers=headers("a"))
    assert changed.status_code == 200 and changed.json()["data"]["recommendation_status"] == "shortlisted"
    assert any(item["candidate_id"] == cid and item["planning_notes"] == "Inspect access" for item in http.get(f"{base}/candidates", headers=headers("a")).json()["data"]["candidates"])
    manual = http.post(f"{base}/candidates/manual", json={"name": "Officer field visit point", "latitude": 15.85, "longitude": 74.50}, headers=headers("a"))
    assert manual.status_code == 201, manual.text
    assert manual.json()["data"]["source_type"] == "officer_manual"
    assert manual.json()["data"]["recommendation_status"] == "needs_review"
    assert http.post(f"{base}/candidates/manual", json={"name": "Outside", "latitude": 20, "longitude": 80}, headers=headers("a")).status_code == 422
    assert http.get(f"/api/v1/projects/{other}/gis/analysis", headers=headers("b")).json()["data"] is None


def test_cached_analysis_survives_snapshot_failure(client):
    http, _ = client
    project_id = http.post("/api/v1/projects", json=project_input(), headers=headers("a")).json()["data"]["id"]
    base = f"/api/v1/projects/{project_id}"
    assert http.post(f"{base}/gis/analyze", json={}, headers=headers("a")).status_code == 201
    from app.services.gis_osm import empty_snapshot
    from app.services.gis_geography import resolve_project_boundary
    from types import SimpleNamespace
    boundary_file, _ = resolve_project_boundary(SimpleNamespace(geography_type="district", state="Karnataka", district="Belagavi"))

    async def unavailable(*_args, **_kwargs):
        return empty_snapshot(boundary_file), "osm_snapshot_unavailable"

    with patch("app.routers.project_gis.get_osm_snapshot", side_effect=unavailable):
        layers = http.get(f"{base}/gis/layers", headers=headers("a")).json()["data"]
        assert layers["data_status"] == "cached_snapshot"
        assert layers["pois"]
    with patch("app.services.project_gis.get_osm_snapshot", side_effect=unavailable):
        response = http.post(f"{base}/gis/analyze", json={}, headers=headers("a"))
        assert response.status_code == 201
        assert response.json()["data"]["summary"]["candidate_locations"] > 0
        assert response.json()["data"]["source_metadata"]["candidate_generation"]["poi_source_status"] == "cached"
    assert http.get(f"{base}/candidates?version=1", headers=headers("a")).json()["data"]["candidates"]


def test_custom_weights_change_ranking_and_unsupported_geography_stays_unavailable(client):
    http, _ = client
    project_id = http.post("/api/v1/projects", json=project_input(), headers=headers("a")).json()["data"]["id"]
    base = f"/api/v1/projects/{project_id}"
    first = http.post(f"{base}/gis/analyze", json={}, headers=headers("a"))
    assert first.status_code == 201, first.text
    original = http.get(f"{base}/candidates", headers=headers("a")).json()["data"]["candidates"]
    weights = {"demand_proxy": .05, "coverage_gap": .10, "road_access": .15,
               "activity_center": .60, "infrastructure_separation": .10}
    second = http.post(f"{base}/gis/analyze", json={"site_weights": weights}, headers=headers("a"))
    assert second.status_code == 201, second.text
    assert second.json()["data"]["version_number"] == 2
    history = http.get(f"{base}/gis/analyses", headers=headers("a")).json()["data"]
    assert [item["version_number"] for item in history] == [2, 1]
    assert http.get(f"{base}/gis/analysis?version=1", headers=headers("a")).json()["data"]["analysis_id"] == first.json()["data"]["analysis_id"]
    assert http.get(f"{base}/gis/gaps?version=1", headers=headers("a")).json()["data"]["cells"]
    assert http.get(f"{base}/candidates?version=1", headers=headers("a")).json()["data"]["candidates"][0]["candidate_id"] == original[0]["candidate_id"]
    assert http.get(f"{base}/gis/analysis?version=99", headers=headers("a")).status_code == 404
    changed = http.get(f"{base}/candidates", headers=headers("a")).json()["data"]["candidates"]
    assert [item["source_object_id"] for item in original[:10]] != [item["source_object_id"] for item in changed[:10]]
    bad = http.post(f"{base}/gis/analyze", json={"site_weights": {"coverage_gap": 1}}, headers=headers("a"))
    assert bad.status_code == 422
    unsupported = {**project_input(), "district": "Future District"}
    other_id = http.post("/api/v1/projects", json=unsupported, headers=headers("a")).json()["data"]["id"]
    assert http.post(f"/api/v1/projects/{other_id}/gis/analyze", json={}, headers=headers("a")).status_code == 422
