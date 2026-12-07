# EV Infra India — Five-page report implementation guide

## Architecture decision
**No Gemini API is required.** The core application is a deterministic analytics and reporting workflow:

1. **React/Vite**: authenticated officer edits project, reviews site shortlist, enters officer remarks, requests report.
2. **Firebase Auth**: identity. Backend independently verifies token and active membership/access rights.
3. **FastAPI** (or existing backend if adequate): orchestrates VAHAN imports, analytics, budget totals, project data, and secure report generation.
4. **Python services**: Pandas, GeoPandas/H3 and optimizer calculate figures; **never** use an LLM to invent counts, site coordinates, prices or cost totals.
5. **Jinja2 + WeasyPrint**: render `EV_INFRA_REPORT_TEMPLATE.html` with project data and controlled chart/map images, return a PDF and save a private versioned copy.
6. **Firestore / private Storage**: store report snapshot metadata, document permissions and PDFs. No publicly readable download URLs.

Gemini can be added in a later phase ONLY for a natural-language copilot or optional narrative drafting grounded in verified analysis. The officer must review generated prose before it enters the report.

## File conventions
- `docs/EV_INFRA_REPORT_TEMPLATE.html` — editable five-page Jinja2 HTML/CSS layout
- `docs/EV_INFRA_5_PAGE_REPORT_TEMPLATE.pdf` — rendered design sample, deliberately showing missing-data placeholders
- `docs/EV_INFRA_REPORT_INTEGRATION.md` — this implementation guide

## Minimal report data contract

```python
context = {
    "project": {"name": "Belagavi EV Infrastructure 2030", "region": "Belagavi District, Karnataka", "budget": "₹5.00 Cr", "target_year": 2030, "code": "EV-KA-BGM-2030"},
    "officer": {"name": officer_name, "department": department, "remarks": remarks},
    "meta": {"issue_date": issue_date, "version": version, "snapshot": immutable_data_snapshot, "review_status": "DRAFT — NOT SUBMITTED"},
    "metrics": {"existing_points": verified_count, "future_demand": forecast_text, "shortlisted_sites": site_count, "capex": capex_text, "vahan_status": vahan_source_status, "charger_status": charger_data_status, "demand_gap": gap_text},
    "sources": {"vahan": vahan_source_and_date, "chargers": charger_source_and_date, "summary": complete_provenance},
    "findings": {"gap_summary": gap_summary, "site_summary": location_rationale, "impact_summary": impact_summary, "methodology": method_description, "limitations": known_limitations},
    "sites": validated_top_sites,  # [{id, area, coordinates, charger_mix, cost, feasibility}, ...]
    "budget": {"equipment": equipment_cost, "electrical": grid_cost, "civil": civil_cost, "land": land_and_permits, "other": other_cost, "annual_opex": opex_cost},
    "impact": {"points_before": baseline_points, "points_after": proposed_points, "access_before": baseline_access, "access_after": proposed_access, "gap_before": baseline_gap_kwh, "gap_after": after_gap_kwh, "capacity_before": baseline_capacity, "capacity_after": proposed_capacity},
    "charts": {"registrations": registrations_chart_path, "charger_mix": inventory_chart_path, "forecast": forecast_chart_path},
    "maps": {"candidates": verified_map_image_path},
    "executive_recommendation": recommendation_text,
}
```

Never pass sensitive untrusted URLs to WeasyPrint for image fetching. Restrict all images to backend-generated, controlled local files or vetted data URLs. Jinja2 HTML escaping should stay enabled. Protect report generation from unsafe HTML, unsupported URL schemes, and unbounded inputs.

## Small rendering service (framework-independent)

```python
from pathlib import Path
from jinja2 import Environment, FileSystemLoader, select_autoescape
from weasyprint import HTML

TEMPLATE_DIR = Path("docs").resolve()
engine = Environment(
    loader=FileSystemLoader(TEMPLATE_DIR),
    autoescape=select_autoescape(["html", "xml"]),
)

def render_report_pdf(validated_context: dict) -> bytes:
    template = engine.get_template("EV_INFRA_REPORT_TEMPLATE.html")
    html = template.render(**validated_context)
    return HTML(string=html, base_url=str(TEMPLATE_DIR)).write_pdf()
```

**Backend endpoint requirements:** Authenticate Firebase token, check project membership for view/report rights, use validated immutable scenario + dataset snapshots, recalculate or verify totals, assemble context, render, verify page count and file size, save private PDF and audit log, then return a time-limited authenticated download. Role checks in React are not authorization.

**Acceptance tests:**
- Output has **exactly five core A4 pages**, except separately requested annexures.
- Report matches saved budget totals and forecast inputs exactly, or refuses stale results.
- Reports for Officer A cannot be downloaded by Officer B without an explicit access grant.
- Every map and data chart includes a source, data date, scope and limits.
- Missing data displays a clear pending/unknown marker, never a fabricated statistic.
- Downloaded reports are correctly labeled draft and not falsely represented as government-approved.
- Charts/maps and long strings do not overflow. Candidate lists longer than the summary table export to separate annexure/CSV.

## Phase ordering
Audit existing site → private officer workspace → verified/importable VAHAN and charger data → forecast/gap/site recommendation → refined CAPEX/OPEX calculator + scenario impact → **report generator last**. Do not add Gemini until the end-to-end deterministic flow passes validation.
