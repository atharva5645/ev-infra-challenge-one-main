"""Phase 2 registration-flow import, provenance, quality, and project isolation."""
import io
import asyncio
from pathlib import Path

from openpyxl import Workbook
from sqlalchemy import inspect, select
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import StaticPool

from app.db.models import (AuditEvent, ProjectVahanSelection, VahanDataset, VahanRegistration,
                           ProjectGisAnalysis, ProjectGisCell, ProjectGisCandidate)
from migrations import phase2_vahan_data
from migrations.phase1_private_workspace import version_table
from app.services.vahan_validation import validate_upload

from test_auth_projects import client, headers, project_input


def test_validation_samples_match_current_project_geographies():
    demo_data = Path(__file__).resolve().parents[2] / "demo-data"
    for filename, state in (("vahan_bangalore_synthetic_validation_sample.csv", "Karnataka"),
                            ("vahan_gujarat_synthetic_validation_sample.csv", "Gujarat")):
        content = (demo_data / filename).read_bytes()
        result = validate_upload(filename, content, state=state, district=None)
        assert result["valid"], result["errors"]
        assert result["quality"]["months_represented"] == 12
        assert result["quality"]["row_count"] == 24


def test_synthetic_upload_cannot_be_labelled_as_official(client):
    http, _ = client
    project_id = http.post("/api/v1/projects", json=project_input(), headers=headers("a")).json()["data"]["id"]
    content = csv_bytes("Karnataka,Belagavi,2025,1,2W,Electric,10")
    imported = http.post(f"/api/v1/projects/{project_id}/vahan/import",
                         files={"file": ("synthetic_demo.csv", content)},
                         data={"source_name": "Synthetic sample", "source_type": "official_aggregate"},
                         headers=headers("a"))
    assert imported.status_code == 201, imported.text
    dataset = imported.json()["data"]
    assert dataset["source_type"] == "synthetic"
    assert dataset["verification_status"] == "demo_only"
    assert any("not official" in warning for warning in dataset["quality_summary"]["warnings"])


def test_phase2_migration_is_additive_and_idempotent(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
    monkeypatch.setattr(phase2_vahan_data, "engine", engine)

    async def check():
        await phase2_vahan_data.migrate()
        await phase2_vahan_data.migrate()
        async with engine.begin() as connection:
            names = await connection.run_sync(lambda sync: set(inspect(sync).get_table_names()))
            versions = (await connection.execute(select(version_table.c.version))).scalars().all()
        await engine.dispose()
        return names, versions

    names, versions = asyncio.run(check())
    assert set(phase2_vahan_data.NEW_TABLES).issubset(names)
    assert versions == [phase2_vahan_data.VERSION]


def csv_bytes(*rows):
    header = "state,district,year,month,vehicle category,fuel type,registration count\n"
    return (header + "\n".join(rows) + "\n").encode()


def test_demo_is_synthetic_flow_and_not_active_stock(client):
    http, _ = client
    project_id = http.post("/api/v1/projects", json=project_input(), headers=headers("a")).json()["data"]["id"]
    base = f"/api/v1/projects/{project_id}/vahan"
    response = http.get(f"{base}/summary", headers=headers("a"))
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["dataset"]["source_type"] == "synthetic"
    assert data["dataset"]["verification_status"] == "demo_only"
    assert data["dataset"]["date_end"] == "2025-10"
    assert data["recorded_ev_registrations"] > 0
    assert data["current_active_ev_population"] is None
    assert data["annual_registrations"][0]["growth_rate_pct"] is None
    assert data["data_quality"]["partial_years"] == [2025]
    assert http.get(f"{base}/summary", headers=headers("b")).status_code == 404
    assert http.get(f"{base}/datasets").status_code == 401


def test_belgaum_project_uses_belagavi_demo_and_accepts_named_import(client):
    http, _ = client
    project = {**project_input(), "district": "belgaum", "state": "karnataka"}
    project_id = http.post("/api/v1/projects", json=project, headers=headers("a")).json()["data"]["id"]
    base = f"/api/v1/projects/{project_id}/vahan"
    summary = http.get(f"{base}/summary", headers=headers("a"))
    assert summary.status_code == 200, summary.text
    assert summary.json()["data"]["dataset"]["source_type"] == "synthetic"
    content = csv_bytes("Karnataka,Belagavi,2024,1,2W,Electric,3")
    preview = http.post(f"{base}/preview", files={"file": ("alias.csv", content)}, headers=headers("a"))
    assert preview.status_code == 200 and preview.json()["data"]["valid"]


def test_preview_import_version_switch_quality_and_isolation(client):
    http, _ = client
    first = http.post("/api/v1/projects", json=project_input(), headers=headers("a")).json()["data"]["id"]
    other = http.post("/api/v1/projects", json=project_input(), headers=headers("b")).json()["data"]["id"]
    base = f"/api/v1/projects/{first}/vahan"
    content = csv_bytes("Karnataka,Belagavi,2024,1,2W,Electric,10", "Karnataka,Belagavi,2024,3,Car,Electric,5")
    preview = http.post(f"{base}/preview", files={"file": ("sample.csv", content)}, headers=headers("a"))
    assert preview.status_code == 200, preview.text
    assert preview.json()["data"]["valid"] is True
    assert preview.json()["data"]["quality"]["missing_months"] == ["2024-02"]
    assert http.post(f"{base}/preview", files={"file": ("sample.csv", content)}, headers=headers("b")).status_code == 404
    imported = http.post(f"{base}/import", files={"file": ("sample.csv", content)},
                         data={"source_name": "Officer supplied aggregate", "source_type": "official_aggregate", "extraction_date": "2025-02-01"}, headers=headers("a"))
    assert imported.status_code == 201, imported.text
    dataset = imported.json()["data"]
    assert dataset["verification_status"] == "imported_unverified"
    assert dataset["version_number"] == 2
    assert http.get(f"{base}/summary", headers=headers("a")).json()["data"]["recorded_ev_registrations"] == 15
    assert http.get(f"/api/v1/projects/{other}/vahan/datasets", headers=headers("b")).json()["data"][-1]["source_type"] == "synthetic"
    assert http.post(f"{base}/import", files={"file": ("sample.csv", content)}, data={"source_name": "Repeat"}, headers=headers("a")).status_code == 409
    versions = http.get(f"{base}/datasets", headers=headers("a")).json()["data"]
    switched = http.patch(f"{base}/active-dataset", json={"dataset_id": versions[0]["dataset_id"]}, headers=headers("a"))
    assert switched.status_code == 200
    assert http.get(f"{base}/summary", headers=headers("a")).json()["data"]["dataset"]["source_type"] == "synthetic"
    assert http.patch(f"{base}/active-dataset", json={"dataset_id": dataset["dataset_id"]}, headers=headers("b")).status_code == 404


def test_invalid_rows_and_xlsx_preview(client):
    http, _ = client
    project_id = http.post("/api/v1/projects", json=project_input(), headers=headers("a")).json()["data"]["id"]
    base = f"/api/v1/projects/{project_id}/vahan"
    bad = csv_bytes("Karnataka,Belagavi,2024,1,2W,Electric,-5", "Karnataka,Belagavi,2024,1,Car,Petrol,2")
    preview = http.post(f"{base}/preview", files={"file": ("bad.csv", bad)}, headers=headers("a")).json()["data"]
    assert not preview["valid"] and len(preview["errors"]) == 2
    assert http.post(f"{base}/import", files={"file": ("bad.csv", bad)}, data={"source_name": "Bad file"}, headers=headers("a")).status_code == 422
    duplicate = csv_bytes("Karnataka,Belagavi,2024,1,2W,Electric,5", "Karnataka,Belagavi,2024,1,Two-Wheeler,Electric,6")
    assert not http.post(f"{base}/preview", files={"file": ("duplicate.csv", duplicate)}, headers=headers("a")).json()["data"]["valid"]
    workbook = Workbook(); sheet = workbook.active
    sheet.append(["state", "district", "year", "month", "vehicle category", "fuel type", "registration count"])
    sheet.append(["Karnataka", "Belagavi", 2024, 1, "3W", "Electric", 7])
    output = io.BytesIO(); workbook.save(output)
    xlsx = http.post(f"{base}/preview", files={"file": ("sample.xlsx", output.getvalue())}, headers=headers("a"))
    assert xlsx.status_code == 200 and xlsx.json()["data"]["valid"]
    imported = http.post(f"{base}/import", files={"file": ("sample.xlsx", output.getvalue())},
                         data={"source_name": "Spreadsheet aggregate"}, headers=headers("a"))
    assert imported.status_code == 201, imported.text
    assert http.get(f"{base}/summary", headers=headers("a")).json()["data"]["recorded_ev_registrations"] == 7


def test_only_owner_can_delete_project_and_its_datasets(client):
    http, maker = client
    first = http.post("/api/v1/projects", json=project_input(), headers=headers("a")).json()["data"]["id"]
    second = http.post("/api/v1/projects", json=project_input(), headers=headers("b")).json()["data"]["id"]
    http.get(f"/api/v1/projects/{first}/vahan/summary", headers=headers("a"))
    assert http.post(f"/api/v1/projects/{first}/gis/analyze", json={}, headers=headers("a")).status_code == 201
    assert http.post(f"/api/v1/admin/projects/{first}/members", json={"officer_id": 3, "project_role": "editor"}, headers=headers("admin")).status_code == 201
    assert http.get(f"/api/v1/projects/{first}", headers=headers("b")).status_code == 200
    assert http.delete(f"/api/v1/projects/{first}", headers=headers("b")).status_code == 404
    assert http.delete(f"/api/v1/projects/{first}").status_code == 401
    deleted = http.delete(f"/api/v1/projects/{first}", headers=headers("a"))
    assert deleted.status_code == 200, deleted.text
    assert http.get(f"/api/v1/projects/{first}", headers=headers("a")).status_code == 404
    assert http.get(f"/api/v1/projects/{second}", headers=headers("b")).status_code == 200

    async def related_rows():
        async with maker() as session:
            datasets = (await session.execute(select(VahanDataset).where(VahanDataset.project_id == first))).scalars().all()
            selections = (await session.execute(select(ProjectVahanSelection).where(ProjectVahanSelection.project_id == first))).scalars().all()
            rows = (await session.execute(select(VahanRegistration))).scalars().all()
            events = (await session.execute(select(AuditEvent).where(AuditEvent.event_type == "PROJECT_DELETED"))).scalars().all()
            analyses = (await session.execute(select(ProjectGisAnalysis).where(ProjectGisAnalysis.project_id == first))).scalars().all()
            cells = (await session.execute(select(ProjectGisCell))).scalars().all()
            candidates = (await session.execute(select(ProjectGisCandidate))).scalars().all()
            return datasets, selections, rows, events, analyses, cells, candidates

    datasets, selections, rows, events, analyses, cells, candidates = asyncio.run(related_rows())
    assert datasets == [] and selections == [] and rows == []
    assert analyses == [] and cells == [] and candidates == []
    assert len(events) == 1 and events[0].project_id is None
