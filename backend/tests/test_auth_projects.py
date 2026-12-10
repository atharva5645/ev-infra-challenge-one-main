"""Phase 1 access-control contract tests; Firebase verifier is replaced only in tests."""
import asyncio
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.db.models import AuditEvent, Officer
from app.db.session import Base, get_db
from app.main import app
from migrations import phase33_project_settings


@pytest.fixture
def client():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
    maker = async_sessionmaker(engine, expire_on_commit=False)

    async def setup():
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with maker() as session:
            session.add_all([
                Officer(firebase_uid="admin", email="admin@example.org", name="Admin", role="admin", approval_status="approved", is_active=1),
                Officer(firebase_uid="a", email="a@example.org", name="Officer A", role="planning_officer", approval_status="approved", is_active=1),
                Officer(firebase_uid="b", email="b@example.org", name="Officer B", role="planning_officer", approval_status="approved", is_active=1),
            ])
            await session.commit()
    asyncio.run(setup())

    async def db_override():
        async with maker() as session:
            yield session

    def verify(token):
        if token not in {"admin", "a", "b", "pending"}:
            raise ValueError("expired")
        return {"uid": token, "email": f"{token}@example.org", "email_verified": True, "name": token}

    app.dependency_overrides[get_db] = db_override
    with patch("app.security.auth.verify_firebase_token", side_effect=verify), patch("app.security.auth.AUTH_MODE", "firebase"):
        yield TestClient(app), maker
    app.dependency_overrides.clear()
    asyncio.run(engine.dispose())


def headers(token):
    return {"Authorization": f"Bearer {token}"}


def project_input():
    return {"name": "Belagavi EV Infrastructure 2030", "geography_type": "district", "state": "Karnataka", "district": "Belagavi", "geography_reference": None, "objective": "Meet future EV demand", "target_year": 2030, "budget_paise": 5_000_000_000}


def test_project_settings_migration_is_additive_and_repeatable(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
    monkeypatch.setattr(phase33_project_settings, "engine", engine)

    async def check():
        async with engine.begin() as connection:
            await connection.execute(text("CREATE TABLE projects (id INTEGER PRIMARY KEY, name TEXT)"))
            await connection.execute(text("INSERT INTO projects (id, name) VALUES (1, 'Existing')"))
        await phase33_project_settings.migrate()
        await phase33_project_settings.migrate()
        async with engine.connect() as connection:
            columns = await connection.run_sync(lambda sync: {item["name"] for item in inspect(sync).get_columns("projects")})
            row = (await connection.execute(text("SELECT name FROM projects WHERE id = 1"))).scalar_one()
        await engine.dispose()
        return columns, row

    columns, row = asyncio.run(check())
    assert "settings" in columns and row == "Existing"


def test_auth_approval_and_token_rejection(client):
    http, _ = client
    assert http.get("/api/v1/projects").status_code == 401
    assert http.get("/api/v1/projects", headers=headers("expired")).status_code == 401
    assert http.get("/api/v1/projects", headers=headers("pending")).status_code == 403
    assert http.get("/api/v1/me", headers=headers("pending")).json()["data"]["approval_status"] == "pending"


def test_project_settings_and_owner_member_management(client):
    http, maker = client
    created = http.post("/api/v1/projects", json=project_input(), headers=headers("a")).json()["data"]
    project_id = created["id"]
    settings = created["settings"]
    assert settings["analysis"]["resolution"] == 6
    assert settings["map"]["view_mode"] == "2d"
    settings["map"]["view_mode"] = "3d"
    settings["map"]["layers"]["borderChargers"] = False
    settings["analysis"]["gap_weights"] = {
        "charger_scarcity": .5, "charger_distance": .2, "road_access": .2, "activity_demand": .1}
    saved = http.patch(f"/api/v1/projects/{project_id}/settings",
                       json={"revision": created["revision"], "settings": settings}, headers=headers("a"))
    assert saved.status_code == 200, saved.text
    assert saved.json()["data"]["settings"] == settings
    assert http.get(f"/api/v1/projects/{project_id}", headers=headers("a")).json()["data"]["settings"] == settings
    assert http.patch(f"/api/v1/projects/{project_id}/settings",
                      json={"revision": created["revision"], "settings": settings}, headers=headers("a")).status_code == 409
    bad = {**settings, "analysis": {**settings["analysis"], "gap_weights": {**settings["analysis"]["gap_weights"], "charger_scarcity": .9}}}
    assert http.patch(f"/api/v1/projects/{project_id}/settings",
                      json={"revision": saved.json()["data"]["revision"], "settings": bad}, headers=headers("a")).status_code == 422

    invite = http.post(f"/api/v1/projects/{project_id}/members",
                       json={"email": "B@example.org", "project_role": "viewer"}, headers=headers("a"))
    assert invite.status_code == 201, invite.text
    assert http.get(f"/api/v1/projects/{project_id}", headers=headers("b")).json()["data"]["access"] == "viewer"
    assert http.get(f"/api/v1/projects/{project_id}/members", headers=headers("b")).status_code == 404
    assert http.patch(f"/api/v1/projects/{project_id}/settings",
                      json={"revision": saved.json()["data"]["revision"], "settings": settings}, headers=headers("b")).status_code == 404
    role = http.patch(f"/api/v1/projects/{project_id}/members/3", json={"project_role": "editor"}, headers=headers("a"))
    assert role.status_code == 200
    assert http.get(f"/api/v1/projects/{project_id}", headers=headers("b")).json()["data"]["access"] == "editor"
    assert http.patch(f"/api/v1/projects/{project_id}/settings",
                      json={"revision": saved.json()["data"]["revision"], "settings": settings}, headers=headers("b")).status_code == 200
    assert http.delete(f"/api/v1/projects/{project_id}/members/3", headers=headers("a")).status_code == 200
    assert http.get(f"/api/v1/projects/{project_id}", headers=headers("b")).status_code == 404

    async def events():
        async with maker() as session:
            return (await session.execute(select(AuditEvent.event_type))).scalars().all()
    assert {"PROJECT_SETTINGS_UPDATED", "PROJECT_MEMBER_ADDED", "PROJECT_MEMBER_ROLE_UPDATED", "PROJECT_MEMBER_REMOVED"}.issubset(set(asyncio.run(events())))


def test_owner_isolation_assignment_revocation_and_audit(client):
    http, maker = client
    created = http.post("/api/v1/projects", json=project_input(), headers=headers("a"))
    assert created.status_code == 201, created.text
    project = created.json()["data"]
    project_id = project["id"]
    assert project["owner_officer_id"] == 2
    assert project["budget_paise"] == 5_000_000_000
    assert len(http.get("/api/v1/projects", headers=headers("b")).json()["data"]) == 0
    assert http.get(f"/api/v1/projects/{project_id}", headers=headers("b")).status_code == 404
    assert http.get(f"/api/v1/projects/{project_id}", headers=headers("admin")).status_code == 404
    assert http.patch(f"/api/v1/projects/{project_id}", json={"revision": 1, "name": "Other"}, headers=headers("b")).status_code == 404
    assert http.get("/api/v1/admin/officers", headers=headers("a")).status_code == 403

    assignment = http.post(f"/api/v1/admin/projects/{project_id}/members", json={"officer_id": 3, "project_role": "viewer"}, headers=headers("admin"))
    assert assignment.status_code == 201, assignment.text
    assert http.get(f"/api/v1/projects/{project_id}", headers=headers("b")).status_code == 200
    assert http.patch(f"/api/v1/projects/{project_id}", json={"revision": 1, "name": "Other"}, headers=headers("b")).status_code == 404
    updated = http.patch(f"/api/v1/projects/{project_id}", json={"revision": 1, "objective": "Updated goal"}, headers=headers("a"))
    assert updated.status_code == 200, updated.text
    assert updated.json()["data"]["revision"] == 2
    assert http.patch(f"/api/v1/projects/{project_id}", json={"revision": 1, "name": "Stale edit"}, headers=headers("a")).status_code == 409
    removed = http.delete(f"/api/v1/admin/projects/{project_id}/members/3", headers=headers("admin"))
    assert removed.status_code == 200
    assert http.get(f"/api/v1/projects/{project_id}", headers=headers("b")).status_code == 404

    async def events():
        async with maker() as session:
            return (await session.execute(select(AuditEvent.event_type))).scalars().all()
    assert {"PROJECT_CREATED", "PROJECT_UPDATED", "PROJECT_MEMBER_ADDED", "PROJECT_MEMBER_REMOVED"}.issubset(set(asyncio.run(events())))


def test_privileged_fields_rejected_and_admin_approval(client):
    http, _ = client
    unsafe = {**project_input(), "owner_officer_id": 3, "role": "admin", "approval_status": "approved"}
    assert http.post("/api/v1/projects", json=unsafe, headers=headers("a")).status_code == 422
    pending = http.get("/api/v1/me", headers=headers("pending")).json()["data"]
    assert http.patch(f"/api/v1/admin/officers/{pending['id']}/approval", json={"approval_status": "approved"}, headers=headers("admin")).status_code == 200
    assert http.get("/api/v1/projects", headers=headers("pending")).status_code == 200
    assert http.patch(f"/api/v1/admin/officers/{pending['id']}/approval", json={"approval_status": "suspended"}, headers=headers("admin")).status_code == 200
    assert http.get("/api/v1/projects", headers=headers("pending")).status_code == 403


def test_demo_identity_reuses_project_api_and_rejects_unknown_header(client):
    http, _ = client
    with patch("app.security.auth.AUTH_MODE", "demo"):
        assert http.get("/api/v1/projects").status_code == 401
        assert http.get("/api/v1/projects", headers={"X-Demo-User-ID": "someone-else"}).status_code == 401
        demo_headers = {"X-Demo-User-ID": "demo-officer-01"}
        officer = http.get("/api/v1/me", headers=demo_headers)
        assert officer.status_code == 200
        assert officer.json()["data"]["role"] == "planning_officer"
        created = http.post("/api/v1/projects", json=project_input(), headers=demo_headers)
        assert created.status_code == 201, created.text
        project = created.json()["data"]
        assert project["owner_officer_id"] == officer.json()["data"]["id"]
        assert http.get(f"/api/v1/projects/{project['id']}", headers=demo_headers).status_code == 200
        assert len(http.get("/api/v1/projects", headers=demo_headers).json()["data"]) == 1
        assert http.get("/api/v1/admin/officers", headers=demo_headers).status_code == 403
    # The same header must have no authority when real identity mode is active.
    assert http.get("/api/v1/projects", headers={"X-Demo-User-ID": "demo-officer-01"}).status_code == 401
