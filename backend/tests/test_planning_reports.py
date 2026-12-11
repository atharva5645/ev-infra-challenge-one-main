"""The saved report template must render as a readable five-page PDF."""

import copy
from io import BytesIO

from PIL import Image
from pypdf import PdfReader

from app.services.planning_reports import _png_uri, render_pdf
from app.routers import project_reports as report_router
from test_auth_projects import client, headers, project_input


def sample_context():
    graphic = _png_uri(Image.new("RGB", (1100, 475), "#f5f9f5"))
    context = {
        "project": {"name": "Belagavi EV Plan", "region": "Belagavi, Karnataka",
                    "geography_type": "district", "target_year": 2030,
                    "objective": "Assess candidate charging sites.", "budget": "INR 15,00,000",
                    "revision": 2},
        "meta": {"version": "REPORT-V1", "generated_at": "2026-12-12T00:00:00+00:00",
                 "status": "draft", "demo": True},
        "officer": {"name": "Test Officer", "organization": "Planning Department",
                    "remarks": {"observations": "Review grid capacity.",
                                "implementation_notes": "Inspect the site.",
                                "administrative_remarks": "Pending approval."}},
        "vahan": {"version": 1, "status": "Synthetic demo dataset", "dataset_id": "demo-1",
                  "source": "Demo registration data", "date_range": "2025-01 to 2025-12",
                  "registrations": 150, "categories": {"Car": 150}},
        "gis": {"known_chargers": 2, "high_gap_cells": 1, "gap_cells": 3,
                "version": 1, "charger_snapshot_date": "2025-10-26",
                "analysis_id": "GIS-1", "map_note": ""},
        "budget": {"funded_count": 1, "capex": "INR 15,00,000",
                   "annual_opex": "INR 1,00,000", "remaining": "INR 0",
                   "scenario_name": "Base plan", "scenario_id": 1,
                   "cost_assumption_version": 1,
                   "breakdown": [{"name": "Equipment", "value": "INR 15,00,000"}]},
        "impact": {"high_gap_near_funded": 1, "high_gap_baseline": 1,
                   "portfolio_benefit": 75, "method": "Saved planning estimate."},
        "candidates": [{"name": "Station site", "id": "C-1", "score": 82,
                        "nearest_km": 2.5, "configuration": "AC station",
                        "capex": "INR 15,00,000", "status": "Shortlisted",
                        "reasons": ["Near a mapped road"],
                        "verification": ["Land access"]}],
        "charts": {key: graphic for key in ("registrations", "categories", "budget", "impact")},
        "maps": {"sites": graphic},
        "sources": ["VAHAN demo", "BEE charger directory"],
        "limitations": ["Field verification required."],
        "editorial": {"executive_summary": "Review rural access.", "registration_analysis": "",
                      "location_notes": "", "budget_notes": "", "recommendations": ""},
    }

    return context


def test_report_uses_repository_template_and_renders_five_pages():
    pdf = render_pdf(sample_context())
    pages = PdfReader(BytesIO(pdf)).pages
    assert len(pages) == 5
    text = "\n".join(page.extract_text() for page in pages)
    assert "Belagavi EV Plan" in text
    assert "Review grid capacity" in text
    assert "Station site" in text
    assert "Review rural access" in text
    assert "{{" not in text


def test_template_preview_is_private_and_does_not_create_a_report(client, monkeypatch):
    http, _ = client
    project_id = http.post("/api/v1/projects", json=project_input(),
                           headers=headers("a")).json()["data"]["id"]
    base = f"/api/v1/projects/{project_id}/reports"
    payload = {"scenario_id": 1, "gis_version": 1,
               "remarks": {"observations": "Inspect the site."}}

    async def fake_context(_db, _project, _officer, _scenario, _version, _remarks, _edits):
        return {"meta": {}}, []

    monkeypatch.setattr(report_router, "build_preview_context", fake_context)
    monkeypatch.setattr(report_router, "render_pdf", lambda _context: b"%PDF-preview")

    assert http.post(f"{base}/preview/pdf", json=payload).status_code == 401
    assert http.post(f"{base}/preview/pdf", json=payload, headers=headers("b")).status_code == 404
    response = http.post(f"{base}/preview/pdf", json=payload, headers=headers("a"))
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert response.content == b"%PDF-preview"
    assert http.get(base, headers=headers("a")).json()["data"] == []


def test_incomplete_project_still_has_a_template_preview(client):
    http, _ = client
    project_id = http.post("/api/v1/projects", json=project_input(),
                           headers=headers("a")).json()["data"]["id"]
    base = f"/api/v1/projects/{project_id}/reports"
    readiness = http.get(f"{base}/preview", headers=headers("a"))
    assert readiness.status_code == 200
    assert readiness.json()["data"]["ready"] is False
    assert readiness.json()["data"]["report"]["project"]["name"] == "Belagavi EV Infrastructure 2030"
    preview = http.post(f"{base}/preview/pdf", headers=headers("a"), json={
        "remarks": {"observations": "Inspect the grid."},
        "edits": {"executive_summary": "Check available data before deciding."},
    })
    assert preview.status_code == 200, preview.text[:300]
    pdf = PdfReader(BytesIO(preview.content))
    assert len(pdf.pages) == 5
    assert "Check available data before deciding" in pdf.pages[0].extract_text()
    assert http.get(base, headers=headers("a")).json()["data"] == []


def test_edited_preview_and_saved_report_use_the_same_template(client, monkeypatch):
    http, _ = client
    project_id = http.post("/api/v1/projects", json=project_input(),
                           headers=headers("a")).json()["data"]["id"]
    base = f"/api/v1/projects/{project_id}/reports"
    payload = {"scenario_id": 1, "gis_version": 1,
               "remarks": {"observations": "Verify grid capacity."},
               "edits": {"executive_summary": "Prioritize the northern corridor.",
                         "recommendations": "Inspect both shortlisted sites."}}

    async def fake_context(_db, _project, _officer, _scenario, _version, remarks, edits):
        context = copy.deepcopy(sample_context())
        context["officer"]["remarks"] = remarks
        context["editorial"] = edits
        return context, []

    monkeypatch.setattr(report_router, "build_preview_context", fake_context)
    monkeypatch.setattr(report_router, "build_context", fake_context)
    preview = http.post(f"{base}/preview/pdf", json=payload, headers=headers("a"))
    assert preview.status_code == 200, preview.text[:300]
    assert "Prioritize the northern corridor" in PdfReader(BytesIO(preview.content)).pages[0].extract_text()
    assert http.get(base, headers=headers("a")).json()["data"] == []

    assert http.post(base, json={**payload, "reviewed_fingerprint": "0" * 64},
                     headers=headers("a")).status_code == 409
    saved = http.post(base, json={**payload, "reviewed_fingerprint":
                                  preview.headers["X-Report-Data-Fingerprint"]}, headers=headers("a"))
    assert saved.status_code == 201, saved.text[:300]
    report_id = saved.json()["data"]["id"]
    downloaded = http.get(f"{base}/{report_id}/download", headers=headers("a"))
    assert downloaded.status_code == 200
    text = "\n".join(page.extract_text() for page in PdfReader(BytesIO(downloaded.content)).pages)
    assert "Prioritize the northern corridor" in text
    assert "Inspect both shortlisted sites" in text
    assert "Verify grid capacity" in text
    assert len(http.get(base, headers=headers("a")).json()["data"]) == 1
