# EV Infra Map India — Grand Finale Roadmap

Planning window: Dec 4–15, 2026; finale Dec 16–18 per supplied Techfest brief. Proposed schedule, not an official deadline change. Work in parallel and protect core functionality before stretch features.

## Definition of success
One reliable end-to-end flow: public map → select Belagavi → authorized officer saves private project → load traceable VAHAN and charger data → calculate gaps and forecast → shortlist recommended sites → calculate budget within ₹5 crore → compare impact → generate private professional PDF. Demonstrate another region using same data schema if available. No fabricated live data.

| Dates | Workstream | Exit criteria |
|---|---|---|
| Dec 4 | Repository audit and scope freeze | Existing features documented, baseline tests, stack confirmed, data availability inventory, Round 1 roadmap located if possible |
| Dec 5–6 | Data + private workspace | Belagavi boundary, dated registration and charger snapshots, validation/import, approved officer login, project persistence and authorization tests |
| Dec 7–8 | Analytical core | Demand/forecast, gap maps, candidate scoring, overlap-aware coverage; hand-calculation tests and missing-data flags |
| Dec 9–10 | Planning and budget | Shortlist editing, refined itemized budget, budget-constrained portfolio, before/after metrics and benchmark |
| Dec 11–12 | Report and integration | Dynamic PDF with maps, charts, site details, methodology; private storage, report revision and exact totals |
| Dec 13 | Validation and polish | End-to-end test, cross-account security, scenario sensitivity, responsive UI, data provenance review |
| Dec 14–15 | Freeze and presentation | Stable local backup, seeded demo accounts, reproducible dataset, methodology and scalability docs, recorded backup demo, jury rehearsal |

## Parallel ownership (suggested four workstreams)
A — frontend/GIS: retain public UI, officer workspace, guided planning and map controls.
B — data: VAHAN import, RTO mapping, charger deduplication, dataset provenance and verification.
C — analytics: forecasting, demand, spatial coverage, site scoring, optimizer, benchmarks.
D — backend/security/report: auth, ownership, APIs, project persistence, PDF generation, tests.
Agree on shared schemas early. Each owner provides tests and integration examples. Adjust staffing to actual team size.

## Priorities
### P0 — must work
- [ ] Existing application regression audit
- [ ] Real or clearly labeled sample VAHAN data; sources and limitations
- [ ] National GIS and one district pilot with coherent charger inventory
- [ ] Approved login, private projects, save/resume, access isolation
- [ ] Forecast, demand and gap assessment
- [ ] Explainable candidate selection and shortlist
- [ ] Refined project-linked CAPEX/OPEX calculator
- [ ] Budget-aware recommendation and measured before/after impact
- [ ] Private downloadable report with maps, costs, assumptions
- [ ] Validation, methodology, scalability, stable demo

### P1 — after P0
- [ ] Dataset upload/refresh UX and version comparisons
- [ ] Scenario comparison and rural equity preference
- [ ] Explicit reviewer sharing and remarks
- [ ] CSV export and additional geography demonstration

### P2 — defer unless time permits
- [ ] AI copilot grounded in calculated metrics
- [ ] Live authorized VAHAN connector (only if actual access is available)
- [ ] CPO/DISCOM/field engineer deployment workflow
- [ ] PostGIS migration or complete map engine rewrite (only if genuinely needed)

## Jury alignment
| Criterion | Weight | Evidence to present |
|---|---:|---|
| Technical robustness | 25% | Formula tests, forecast holdout, optimizer benchmark, coverage overlap handling |
| Data quality | 20% | Source register, extraction dates, RTO caveats, dedup report, synthetic labels |
| Practical usability | 20% | Officer login, simple guided workspace, private report export |
| Innovation | 15% | Explainable budget-constrained site portfolio and scenario comparison |
| Scalability | 10% | Reusable geography schema, cached analytics, source adapters, roadmap |
| Presentation | 10% | One coherent live story, concise explanation, backup demo |

## Suggested six-minute demonstration (not official duration)
0:00 problem and national map; 0:40 Belagavi and VAHAN data; 1:30 save private project and analyze gaps; 2:30 explain shortlisted sites; 3:30 change budget and compare impact; 4:30 generate PDF; 5:20 show validation, privacy and scalability. Prepare to defend source freshness, active fleet assumptions, road accessibility, grid uncertainty, unit costs and optimization limitations.

## Release gates
No P2 until P0 works. Freeze risky changes by Dec 14. If official VAHAN API unavailable, use authorized dated CSV/import fixture and disclose it. If electrical data missing, mark proposed sites pending feasibility; never invent approval. If map/network fails, use local cached lawful assets and offline demo. If verified data is incomplete, show partial coverage and uncertainty rather than fill gaps silently. Never present sample outputs as measured results.
