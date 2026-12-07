# EV Infra Map India — Design

## 1. Purpose and scope

EV Infra Map India is a full-stack decision-support prototype for exploring public EV charging infrastructure in India. It is aimed at planners, charge-point operators, researchers, and drivers who need to:

- browse a dated public charging-station directory on a map;
- compare directory distribution and vehicle-class context;
- identify district-level station-count gaps;
- test charger-demand and budget-allocation scenarios; and
- simulate charging stops on a small set of representative inter-city corridors.

The product is a planning and exploration tool. It is **not** a live charger-availability service, road-navigation product, official infrastructure target, or verified site-selection system.

## 2. Architecture

```mermaid
flowchart LR
  U[Browser] --> F[React 19 + TypeScript + Vite]
  F -->|REST /api/v1| A[FastAPI service]
  A --> C[In-process TTL cache and rate limiter]
  C -->|preferred refresh| X[EV Charging Stations API]
  C -->|fallback| S[BEE snapshot JSON]
  A --> D[(SQLite / aiosqlite)]
  D --> B[BEE-derived station records]
  D --> V[VAHAN-derived registration records]
  A --> E[Analytics and planning services]
  E --> F
```

The frontend is a single-page application. It calls the backend through a small typed API client; in development the default backend URL is `http://127.0.0.1:8000`, while deployed builds use `VITE_API_BASE_URL` when supplied.

The FastAPI application is both an API façade and the calculation layer. It reads a bundled SQLite database for the database-backed analytics, calls the upstream charging-directory API when possible, and falls back to a checked-in BEE snapshot for supported upstream paths. The upstream-response cache has a one-hour TTL, up to 256 entries, and a process-wide 90-request/15-minute guardrail. Dashboard refreshes are also throttled to once per minute.

## 3. Client design

`frontend/src/App.tsx` owns navigation and lazy-loads feature pages. The main sections are:

| Section | Primary capability |
| --- | --- |
| National Map | Leaflet map, station directory search/filtering, paging, marker clustering, optional H3 layer |
| Dashboard | National and query-scoped directory summaries and distributions |
| Gap Assessment | District station-scarcity score with visible weights and caveats |
| Charger Planner | User-input station-requirement estimate |
| Budget Optimizer | Budget-constrained district-package recommendations |
| Trip Planner | Representative corridor energy model and sampled station-stop suggestions |
| Methodology & Data | Source, assumptions, and limitation disclosure |
| Reports & Scalability | Browser-printable, timestamped reports built from successful API results |

The client uses `AbortController` for cancellable requests and displays meaningful API errors. The map deliberately degrades to `demoStations` only when the API cannot be reached; those records are marked as illustrative rather than presented as directory data. A health ping is sent on load, when the page regains focus, and every 10 minutes to mitigate Render free-tier cold starts.

Map tiles are provided by Leaflet's configured tile layer. Stations are manually clustered in screen-space; this avoids another clustering dependency but means clustering is limited to currently loaded records. Directory responses are paged with a maximum of 100 rows, and search and vehicle-class filtering occur against that loaded page.

## 4. Backend design

### API responsibilities

`backend/app/main.py` exposes health, directory, analytics, planning, trip, and advanced spatial endpoints.

| Endpoint group | Endpoints | Responsibility |
| --- | --- | --- |
| Health | `GET /health` | Liveness and database connectivity signal |
| Directory | `GET /chargers`, `/states`, `/districts` | Normalized paged station directory and geographic options |
| Summary and gaps | `GET /analytics/summary`, `POST /analytics/gap-assessment` | Page-level distributions and transparent district scoring |
| Planning | `POST /requirements`, `POST /optimize` | Scenario-based infrastructure demand and budget allocation |
| Trip planning | `GET /trip/corridors`, `POST /trip/plan` | Corridor metadata and energy/stop simulation |
| Database analytics | `GET /analytics/ev-registrations`, `/analytics/hex-metrics`, `/analytics/class-comparison` | VAHAN context, H3 metrics, and class disparity analysis |
| Candidate sites | `GET /planning/candidate-sites` | Persisted candidate records plus derived corridor dead-zone suggestions |

All API responses are structured as successful `data` payloads with metadata where applicable. Pydantic request/response models define input validation and response shapes. The API applies CORS using the `ALLOWED_ORIGINS` environment variable (the deployment config currently permits all origins).

### External directory access and resilience

The primary directory source is `https://ev-charging-stations-api.vercel.app`. The backend normalizes upstream rows into a consistent station representation, validates identities and coordinates, and records source/snapshot metadata. For `meta`, `states`, `connectors`, `operators`, `cities`, and `stations`, it can read `backend/app/data/bee_snapshot.json` if the upstream is unavailable. This makes the prototype demonstrable without network access, but the included snapshot covers selected priority states and sampled station pages rather than a comprehensive, current national station feed.

## 5. Data design

### Runtime store

The default runtime database is `backend/ev_infra.db`, accessed asynchronously with SQLAlchemy and `aiosqlite`. `DATABASE_URL` may instead point at PostgreSQL; `postgresql://` URLs are adapted to `postgresql+asyncpg://`.

The SQLite ORM schema expands the portable database foundation and includes:

| Entity | Role |
| --- | --- |
| `states`, `districts` | Geographic reference data and directory aggregates |
| `charger_source_records` | Raw source provenance per input row |
| `chargers_unified` | Normalized, coordinate-valid station records |
| `ev_registrations` | District and vehicle-class registration metrics |
| `hex_metrics` | Persistable H3-style analytical outputs |
| `candidate_sites` | Proposed planning locations and costs |
| `assumptions` | Named planning assumptions and provenance |
| `optimizer_runs` | Future/persisted optimization run data |

`database/schema.sql` supplies a PostgreSQL-oriented foundation with constraints and indexes, and `database/seed.sql` is explicitly synthetic development data. The application database is initialized from the BEE snapshot and `vahan_registrations.json` by `app/db/ingest.py` when it is empty. The snapshot builder script fetches selected BEE-derived directory material and writes the offline snapshot; it is an operational refresh utility, not an automated scheduled pipeline.

### Data provenance

- Charging directory: BEE-attributed snapshot dated **26 October 2025**, obtained through the EV Charging Stations API and/or bundled locally.
- EV registrations: calibrated VAHAN/MoRTH-derived records in the bundled JSON dataset.
- Scenario inputs: values entered by the user, such as EV population, coverage target, costs, budget, and AC/DC allocation.
- Corridors and derived candidate sites: representative model outputs, not independently verified locations or routes.

## 6. Analytical and planning models

The services are intentionally transparent and return assumptions and limitations alongside results.

- **Dashboard analytics:** source-provided national totals remain national even when a user applies a query filter. Charger type, power, coordinate, and operator-style visualizations are calculated from the returned page, not inferred to represent all matching stations.
- **Gap assessment:** calculates a 0–100 weighted mean of relative station scarcity, target shortfall, and—when available—vehicle compatibility gap. The default target is 25 station-directory rows per district. Priority is High at 70+, Medium at 40–69, otherwise Monitor.
- **Requirements estimator:** calculates covered projected EVs, divides by user-supplied EVs-per-station, subtracts the state directory count, then apportions whole additional stations between AC and DC using the selected mix and costs.
- **Budget optimizer:** creates one hypothetical district opportunity per district, scores benefit per estimated station-package cost, and greedily selects packages within the INR budget. It is deterministic and explainable, not a mathematical optimum or a verified site plan.
- **Trip planner:** estimates energy from representative-corridor distance, consumption, battery capacity, starting state of charge, and reserve. It samples at most 100 valid-coordinate station rows per corridor state, projects them to the corridor, bins coverage in 50 km segments, and proposes reachable stops assuming charge-to-100% behavior.
- **H3 metrics:** calculates hexagonal spatial analytics from database charger records and a registration-demand proxy at H3 resolution 7 or 8.
- **Class comparison:** compares district EV registration mix with the directory's declared charger compatibility.

## 7. Deployment and operations

Two deployment forms are included:

- `render.yaml` defines a Python FastAPI web service and a separately built Vite static frontend.
- `Dockerfile` builds the frontend with Node 20, packages it with Python 3.13, then serves the static bundle from FastAPI when `frontend/dist` is present.

For local development, `run-backend.bat`, `run-frontend.bat`, and `start-all.bat` provide Windows launch paths. The backend can also be started with Uvicorn and the frontend with `npm run dev`. Backend calculation and request-validation tests live under `backend/tests` and run with `python -m unittest discover -s tests -v` from `backend/`.

## 8. Security, reliability, and known boundaries

The project currently has no identity, authorization, tenancy, audit trail, durable job queue, or automated source-refresh workflow. It is appropriate for public prototype use only after reviewing CORS, dependency pinning, deployment secrets, and external-source terms.

Important interpretation boundaries are built into the UI and API metadata:

- station directory data is dated and does not indicate live uptime, connector occupancy, price, or access conditions;
- page limits and first-page sampling must not be interpreted as full spatial coverage;
- district counts are proxies, not evidence of demand, population access, grid capacity, land availability, or site feasibility;
- representative trip corridors are not road routing, and straight-line station proximity is not a real detour calculation;
- PostgreSQL/PostGIS, governed ingestion, verified demand layers, routing, and operational monitoring are roadmap capabilities, not active production subsystems.

## 9. Extension path

The existing boundaries support an incremental production path:

1. Move the bundled datasets into governed, versioned ingestion jobs with provenance, quality checks, and refresh monitoring.
2. Run PostgreSQL with PostGIS and authoritative administrative boundaries; add spatial indexes and validated geographic joins.
3. Integrate verified EV demand, population, roads, grid capacity, land/host availability, and real charger status where licensing permits.
4. Replace heuristic planning with calibrated demand models and auditable optimization; retain scenario assumptions in persistent runs.
5. Add authentication, role-based access, rate limiting at the edge, observability, tests for source changes, and deployment-specific CORS controls.
