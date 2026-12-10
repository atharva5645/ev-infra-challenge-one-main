"""Phase 4 server costing, assumption history, portfolio and access contracts."""
import asyncio
from decimal import Decimal

from app.db.models import ProjectGisAnalysis, ProjectGisCandidate
from app.services.project_budget import DEFAULT_ITEMS, estimate_site
from app.services.budget_optimizer import optimize_portfolio
from migrations import phase4_budget
from test_auth_projects import client, headers, project_input
from sqlalchemy import inspect, text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import StaticPool


def prices():
    return {code: amount for code, _, _, _, amount in DEFAULT_ITEMS}


def test_itemized_costs_and_unknown_land():
    result = estimate_site([{"type": "DC_60KW", "quantity": 2}, {"type": "AC_22KW", "quantity": 1}], prices(), Decimal("10"))
    assert result["equipment_cost_paise"] == prices()["DC_60KW"] * 2 + prices()["AC_22KW"] + prices()["CONTROL"]
    assert result["electrical_cost_paise"] == prices()["ELECTRICAL"] * 3
    assert result["civil_cost_paise"] == prices()["CIVIL"] * 3
    assert result["installation_cost_paise"] == prices()["INSTALLATION"] * 3
    subtotal = sum(result[key] for key in ("equipment_cost_paise", "electrical_cost_paise", "civil_cost_paise", "installation_cost_paise", "software_cost_paise"))
    assert result["contingency_cost_paise"] == subtotal // 10
    assert result["total_capex_paise"] == subtotal + result["contingency_cost_paise"]
    assert sum(line["subtotal_paise"] for line in result["lines"]) == subtotal
    assert result["annual_opex_paise"] == prices()["OPEX_MAINTENANCE"] * 3 + prices()["OPEX_CONNECTIVITY"]
    assert result["land_cost_paise"] is None and result["land_included"] is False
    with_land = estimate_site([{"type": "AC_22KW", "quantity": 1}], prices(), Decimal("10"), 10000000)
    assert with_land["land_cost_paise"] == 10000000 and with_land["land_included"]


def test_deterministic_optimizer_and_overlap():
    estimate = {"total_capex_paise": 100000000, "annual_opex_paise": 1000000}
    def site(code, lat):
        return {"candidate_id": code, "name": code, "latitude": lat, "longitude": 74.0,
                "suitability_score": 80, "coverage_gap_score": 80, "demand_score": 80,
                "road_access_score": 80, "estimate": estimate}
    items = [site("A", 15.0), site("B", 15.005), site("C", 15.2)]
    weights = {"suitability": .4, "gap": .3, "demand": .2, "road": .1}
    first = optimize_portfolio(items, 200000000, weights)
    assert first == optimize_portfolio(items, 200000000, weights)
    assert first["total_capex_paise"] <= first["budget_paise"]
    assert {row["candidate_id"] for row in first["selected_sites"]} == {"A", "C"}
    all_three = optimize_portfolio(items, 300000000, weights)
    assert all_three["funded_site_count"] == 3
    assert all_three["portfolio_benefit"] < sum(80 for _ in items)


def test_phase4_migration_preserves_existing_project(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
    monkeypatch.setattr(phase4_budget, "engine", engine)

    async def check():
        async with engine.begin() as connection:
            await connection.execute(text("CREATE TABLE projects (id INTEGER PRIMARY KEY, name TEXT)"))
            await connection.execute(text("INSERT INTO projects VALUES (1, 'Existing')"))
        await phase4_budget.migrate()
        await phase4_budget.migrate()
        async with engine.connect() as connection:
            tables = await connection.run_sync(lambda sync: set(inspect(sync).get_table_names()))
            name = (await connection.execute(text("SELECT name FROM projects WHERE id=1"))).scalar_one()
        await engine.dispose()
        return tables, name

    tables, name = asyncio.run(check())
    assert {"cost_assumptions", "site_budget_plans", "budget_scenarios"}.issubset(tables)
    assert name == "Existing"


def test_budget_api_versioning_manual_portfolio_and_scenarios(client):
    http, maker = client
    project_id = http.post("/api/v1/projects", json=project_input(), headers=headers("a")).json()["data"]["id"]
    base = f"/api/v1/projects/{project_id}/budget"
    assert http.get(base, headers=headers("b")).status_code == 404
    assert http.get(base, headers=headers("a")).json()["data"]["sites"] == []

    async def add_candidate():
        async with maker() as db:
            analysis = ProjectGisAnalysis(analysis_id="test-budget-gis", project_id=project_id, version_number=1,
                boundary_shape_id="test", boundary_source_version="test", charger_snapshot_date="2026-01-01",
                osm_snapshot_at="2026-01-01", algorithm_version="test", gap_weights={}, site_weights={},
                boundary_geojson={}, source_metadata={}, summary={}, created_by_officer_id=2)
            db.add(analysis)
            await db.flush()
            db.add(ProjectGisCandidate(candidate_id="TEST-CAND-1", analysis_id=analysis.id, project_id=project_id,
                name="Mapped site", latitude=15.8, longitude=74.5, source_type="osm", is_active=True,
                poi_type="parking", road_access_score=70, activity_score=70, demand_score=70,
                coverage_gap_score=90, separation_score=80, suitability_score=85,
                recommendation_status="shortlisted", verification_status="field_verification_required",
                reasons=[], pending_verification=["Site survey"]))
            await db.commit()
    asyncio.run(add_candidate())

    costs = http.get(f"{base}/assumptions", headers=headers("a")).json()["data"]
    assert costs["version"] == 1 and len(costs["items"]) >= 10
    payload = {"chargers": [{"type": "DC_60KW", "quantity": 2}], "contingency_percent": 10}
    assert http.post(f"{base}/sites/TEST-CAND-1/estimate", json=payload, headers=headers("b")).status_code == 404
    preview = http.post(f"{base}/sites/TEST-CAND-1/estimate", json=payload, headers=headers("a"))
    assert preview.status_code == 200, preview.text
    assert preview.json()["data"]["land_cost_paise"] is None
    saved = http.patch(f"{base}/sites/TEST-CAND-1", json={**payload, "included": True}, headers=headers("a"))
    assert saved.status_code == 200, saved.text
    before = saved.json()["data"]
    assert before["funded_site_count"] == 1 and before["selected_capex_paise"] > 0
    assert before["sites"][0]["plan"]["assumption_version"] == 1
    assert http.patch(f"{base}/assumptions", json={"item_code": "DC_60KW", "unit_cost_paise": 900000000,
        "source": "New planning estimate", "verification_status": "planning_assumption"}, headers=headers("b")).status_code == 404
    edited = http.patch(f"{base}/assumptions", json={"item_code": "DC_60KW", "unit_cost_paise": 900000000,
        "source": "New planning estimate", "verification_status": "planning_assumption"}, headers=headers("a"))
    assert edited.status_code == 200, edited.text
    assert edited.json()["data"]["version"] == 2
    unchanged = http.get(base, headers=headers("a")).json()["data"]
    assert unchanged["selected_capex_paise"] == before["selected_capex_paise"]
    assert unchanged["sites"][0]["plan"]["assumption_version"] == 1
    recalculated = http.patch(f"{base}/sites/TEST-CAND-1", json={**payload, "included": True}, headers=headers("a")).json()["data"]
    assert recalculated["sites"][0]["plan"]["assumption_version"] == 2
    assert recalculated["selected_capex_paise"] > before["selected_capex_paise"]
    scenario = http.post(f"{base}/scenarios", json={"name": "Official budget"}, headers=headers("a"))
    assert scenario.status_code == 201, scenario.text
    assert scenario.json()["data"]["result"]["total_capex_paise"] <= project_input()["budget_paise"]
    assert len(http.get(f"{base}/scenarios", headers=headers("a")).json()["data"]) == 1
    assert http.post(f"{base}/optimize", json={"budget_paise": 0}, headers=headers("a")).json()["data"]["funded_site_count"] == 0
