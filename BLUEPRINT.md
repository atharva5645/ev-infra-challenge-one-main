# EV Infra Map India: Full Project Blueprint

## Product contract

**EV Infra Map India** is a geospatial EV-charging intelligence and scenario-planning prototype for India. Its core contract is to make dated, source-labelled directory data and transparent modelling available through an interactive map and planning workspace.

It supports four user journeys:

1. **Explore:** locate and filter sampled public charging directory records on the National Map.
2. **Understand:** inspect national/filer-scoped aggregates, EV registrations, H3 gap cells, and vehicle-class disparity.
3. **Plan:** calculate infrastructure requirements and allocate an illustrative capital budget by district.
4. **Travel:** test a representative inter-city EV journey and identify sampled, near-route charging options.

Every outcome is accompanied by its source, scope, assumptions, and limitations. The system must never represent sampled rows, illustrative records, or scenario outputs as live operational truth.

## Current implementation topology

```mermaid
flowchart TB
  User --> Web[React single-page application]
  Web --> Client[chargerApi.ts: typed REST client]
  Client --> API[FastAPI /api/v1]

  API --> Guard[Input validation, CORS, cache, request-rate guard]
  Guard --> Upstream[EV Charging Stations API]
  Guard --> Snapshot[BEE snapshot fallback JSON]
  API --> Services[Planning and analytics services]
  Services --> SQLite[(ev_infra.db)]
  SQLite --> BEE[BEE-derived directory records]
  SQLite --> VAHAN[VAHAN-derived registration records]
  Services --> API
  API --> Client
  Client --> Web
```

## Repository map

```text
EV-infra-main/
├── frontend/                         React 19 + Vite + TypeScript SPA
│   ├── src/App.tsx                   navigation shell, lazy-loading, health ping
│   ├── src/components/               feature pages
│   ├── src/services/chargerApi.ts    API client, response validation, errors
│   ├── src/types/                    frontend domain contracts
│   ├── src/data/demoStations.ts      marked illustrative offline map fallback
│   └── src/styles.css                application styling
├── backend/                          Python FastAPI service
│   ├── app/main.py                   routes, source proxy/fallback, response metadata
│   ├── app/models/                   Pydantic API contracts
│   ├── app/services/                 deterministic planning/analytics algorithms
│   ├── app/db/                       SQLAlchemy models, sessions, ingestion
│   ├── app/data/                     BEE snapshot and VAHAN records
│   ├── scripts/                      snapshot and VAHAN-data generation helpers
│   ├── tests/                        planning and trip calculation tests
│   └── ev_infra.db                   bundled SQLite runtime database
├── database/                         portable PostgreSQL foundation and seed data
├── docs/images/                      README/UI visual assets
├── Dockerfile                        single-container frontend build + FastAPI runtime
├── render.yaml                       Render backend + static frontend deployment
├── run-backend.bat                   Windows backend launcher
├── run-frontend.bat                  Windows frontend launcher
└── start-all.bat                     Windows two-service launcher
```

## Frontend blueprint

### Application shell

`App.tsx` owns the selected section and responsive sidebar state. `NationalMap` is loaded eagerly; the remaining feature pages are lazy-loaded with React `Suspense` to reduce initial JavaScript work. The client wakes the backend at page load, every ten minutes, and when the tab becomes visible again.

### Page-to-API mapping

| Page | Primary APIs | Main output |
| --- | --- | --- |
| National Map | `GET /states`, `GET /chargers`, `GET /analytics/hex-metrics` | Leaflet map, clusters, station detail popups, optional hex overlay |
| Decision Dashboard | `GET /analytics/summary` | Source-aware national/query summary and distributions |
| Gap Assessment | `GET /states`, `GET /districts`, `POST /analytics/gap-assessment` | District score, factors, rank, priority, caveats |
| Charger Planner | `GET /states`, `POST /requirements` | Additional AC/DC station scenario and investment estimate |
| Budget Optimizer | `GET /states`, `POST /optimize`, `GET /planning/candidate-sites` | Ranked district packages and budget allocation |
| Trip Planner | `GET /trip/corridors`, `POST /trip/plan` | Energy balance, sampled stop sequence, coverage bins, dead zones |
| Methodology & Data | API/data contract context | Method, source, and caveat explanation |
| Reports & Scalability | summary plus selected planner APIs | Browser-printable timestamped report; never synthesizes missing results |

### Client data rules

- `chargerApi.ts` is the only network access layer. It derives the base URL from `VITE_API_BASE_URL`, defaults to local FastAPI in development, and checks the success envelope before returning data.
- Requests use `AbortController` when components unmount or inputs change.
- The API client converts non-2xx responses into user-readable errors, including `Retry-After` when present.
- The map fallback is deliberately isolated: only when the backend cannot be contacted are `demoStations` shown, with a visible illustrative label.
- Map station search and class filters are client-side filters of the currently loaded page. Pagination is therefore essential to see other upstream directory rows.

### Mapping design

Leaflet and React Leaflet render India-bounded maps. Marker clusters are calculated in screen-space buckets (48 pixels) at the current zoom level. This is lightweight and predictable, but it is not server-side clustering and works only with rows already loaded into the client. H3 polygons are rendered only when requested and come from the database-backed hex-metrics endpoint.

## Backend blueprint

### Application lifecycle and configuration

The service starts through `uvicorn app.main:app`. Its lifespan seeds the SQLite store when empty. Core configuration is environment-driven:

| Setting | Default/meaning |
| --- | --- |
| `DATABASE_URL` | bundled SQLite URL; PostgreSQL is supported through `postgresql+asyncpg` conversion |
| `ALLOWED_ORIGINS` | CORS allow-list; deployment currently configures `*` |
| `PORT` | web-server port, default 8000 in the Docker image |
| `VITE_API_BASE_URL` | frontend API host for production static builds |

### Directory gateway

The directory gateway is implemented in `main.py` and follows this decision path:

```mermaid
sequenceDiagram
  participant UI as Frontend
  participant API as FastAPI
  participant Cache as In-memory cache
  participant Source as Upstream directory API
  participant Snap as Bundled BEE snapshot

  UI->>API: directory / summary request
  API->>Cache: lookup by path and parameters
  alt fresh cached response
    Cache-->>API: cached envelope
  else refresh allowed
    API->>Source: request upstream
    alt source succeeds
      Source-->>API: source envelope
      API->>Cache: cache for one hour
    else source fails or is constrained
      API->>Snap: read matching local snapshot data
      Snap-->>API: snapshot envelope where supported
    end
  end
  API-->>UI: normalized data + source/scope metadata
```

The upstream base is `https://ev-charging-stations-api.vercel.app`. The process keeps at most 256 cached responses for one hour and permits up to 90 source requests per 15 minutes. Summary refreshes have an additional one-minute guard. Fallback supports source-style `meta`, `states`, `connectors`, `operators`, `cities`, and `stations` paths, provided the requested data is included in the local snapshot.

### API surface

| Method | Path | Inputs | Behaviour |
| --- | --- | --- | --- |
| GET | `/health` | — | health/database availability |
| GET | `/api/v1/chargers` | state, district, page, limit | validates/normalizes paged directory rows |
| GET | `/api/v1/states` | — | source state/UT options |
| GET | `/api/v1/districts` | state | district aggregates from city directory |
| GET | `/api/v1/analytics/summary` | state, district, vehicle class, page, limit, refresh | national source aggregates plus page-scoped calculations |
| POST | `/api/v1/analytics/gap-assessment` | state, district, optional class, target, weights | deterministic district station-gap proxy |
| POST | `/api/v1/requirements` | state, class, EV counts, target, costs, mix | scenario station and investment estimate |
| POST | `/api/v1/optimize` | state, budget, objective, costs, mix, weights | deterministic greedy district-package plan |
| GET | `/api/v1/trip/corridors` | — | five representative corridor definitions |
| POST | `/api/v1/trip/plan` | corridor, vehicle/energy profile, search radius | energy plan and sampled nearby stops |
| GET | `/api/v1/analytics/ev-registrations` | state, district, class | database-backed VAHAN-derived registration records |
| GET | `/api/v1/analytics/hex-metrics` | state, district, H3 resolution 7–8 | live-computed H3 cells and gap scores |
| GET | `/api/v1/analytics/class-comparison` | state | 2W/3W and 4W infrastructure disparity |
| GET | `/api/v1/planning/candidate-sites` | state, include corridor dead zones | stored and model-derived planning candidates |

Pydantic contracts forbid unexpected fields for planning/trip requests and enforce domain ranges, including non-negative investments, valid percentage ranges, and a starting state of charge above the reserve.

## Data blueprint

### Runtime data model

```mermaid
erDiagram
  STATES ||--o{ DISTRICTS : contains
  DISTRICTS ||--o{ CHARGER_SOURCE_RECORDS : locates
  DISTRICTS ||--o{ CHARGERS_UNIFIED : locates
  CHARGER_SOURCE_RECORDS ||--o| CHARGERS_UNIFIED : normalizes_to
  STATES ||--o{ EV_REGISTRATIONS : groups
  DISTRICTS ||--o{ EV_REGISTRATIONS : reports
  DISTRICTS ||--o{ CANDIDATE_SITES : contains

  STATES { string state_code PK
           string state_name
           int stations_count }
  DISTRICTS { string district_code PK
              string state_code FK
              string district_name
              int station_count }
  CHARGER_SOURCE_RECORDS { int source_record_id PK
                           string source_name
                           string source_record_key
                           json raw_attributes }
  CHARGERS_UNIFIED { int charger_id PK
                     string source_id
                     string station_name
                     float latitude
                     float longitude
                     json supported_vehicle_classes }
  EV_REGISTRATIONS { int registration_id PK
                     string district_code FK
                     string vehicle_class
                     date reporting_period
                     int ev_count }
  CANDIDATE_SITES { int candidate_site_id PK
                    string state_name
                    string district_name
                    float latitude
                    float longitude
                    decimal estimated_cost_inr }
```

Additional tables are `hex_metrics`, `assumptions`, and `optimizer_runs`. The ORM schema used by SQLite includes fields needed by current APIs, such as state/district denormalized names, connector metadata, confidence, and candidate-site origin type. `database/schema.sql` provides a portable PostgreSQL foundation with foreign keys, checks, and common query indexes; it intentionally does not require PostGIS.

### Ingestion

`app/db/ingest.py` creates tables and seeds an empty runtime database. It:

1. loads `bee_snapshot.json`;
2. creates states and district aggregates from the snapshot city directories;
3. preserves source records and normalizes geocoded station records into `chargers_unified`;
4. inserts baseline documented planning assumptions; and
5. loads VAHAN-derived records from `vahan_registrations.json`.

`backend/scripts/build_snapshot.py` creates the local BEE-derived snapshot. Its present scope is selected priority states and the first 100 source rows per state; therefore it should not be treated as a nationwide complete extract. `generate_vahan_data.py` supports preparation of the bundled registration dataset.

## Calculation blueprint

### 1. Gap assessment

For the selected district, the service calculates a 0–100 score from configured weights:

```text
station scarcity       = 1 - district station rows / highest district station rows in state
target shortfall       = max(0, (target rows - district station rows) / target rows)
compatibility gap      = 1 - compatible known rows / known-class rows
gap score              = 100 × weighted mean of available factors
```

When no vehicle class is selected or class data is unavailable, unavailable factors are removed and active weights are renormalized. The default target is 25 directory rows per district. Priority labels are High (70+), Medium (40–69), and Monitor (under 40).

### 2. Charger requirements

```text
covered projected EVs = ceil(projected EVs × target coverage / 100)
required stations     = ceil(covered projected EVs / target EVs per station)
additional stations   = max(0, required stations - existing state station rows)
```

The selected AC percentage is rounded into whole AC stations; the balance is DC. Costs are user inputs. Existing counts remain all-class directory rows, even if a vehicle class is selected for the scenario.

### 3. Budget optimization

Each district in the source city directory becomes one **hypothetical district-level opportunity**, not a real host site. The optimizer calculates a relative benefit from requested coverage, gap-reduction, and equity weights; divides by an estimated AC/DC package cost; ranks candidates deterministically; and adds packages greedily without exceeding the INR budget. The output supplies both ranked candidates and the selected recommendations, as well as remaining budget and scoring method.

### 4. Trip planning

Five corridor simulations exist: Bengaluru–Mysuru, Delhi–Agra, Mumbai–Pune, Chennai–Puducherry, and Hyderabad–Vijayawada. Distance is the representative polyline length multiplied by a corridor-specific road factor.

```text
journey energy         = route distance × consumption / 100
available battery      = capacity × starting SoC / 100
reserve energy         = capacity × reserve percentage / 100
usable energy          = available battery - reserve energy
```

The backend samples page 1 (up to 100 valid-coordinate records) for each corridor state, projects sampled stations to the representative line, applies a configurable straight-line buffer, and divides the route into 50 km coverage bins. If charging is necessary, it selects reachable sampled stations while preserving reserve and assumes a charge to 100% at each stop. It returns infeasibility rather than inventing an arrival SoC.

### 5. H3 spatial metrics

For database charger records in a requested state/district, H3 resolution 7 or 8 cells are built at runtime. The current formula is:

```text
gap = 0.40 × (1 / (1 + chargers))
    + 0.35 × min(1, nearest-charger distance km / 10)
    + 0.25 × min(1, allocated EV-demand proxy / 400)
```

Nearest distance is Haversine distance from the hex centroid. Demand is allocated from district VAHAN totals, so this is a spatial proxy, not a measured demand surface.

## Deployment blueprint

### Local development

```text
Backend:  cd backend && python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
Frontend: cd frontend && npm run dev
Tests:    cd backend && python -m unittest discover -s tests -v
```

Windows launchers assume a backend virtual environment at `backend/.venv` and run the two processes in separate command windows.

### Hosted forms

| Option | Shape |
| --- | --- |
| Render | Python web service from `backend/` plus separately built static Vite service from `frontend/` |
| Docker | Node 20 build stage creates `frontend/dist`; Python 3.13 runtime serves FastAPI and mounts that bundle when present |
| Vercel frontend | SPA rewrite sends paths to `index.html`; it requires an accessible separately hosted API base URL |

## Quality, observability, and security status

### Existing safeguards

- Pydantic input validation and bounded query parameters.
- Normalization checks for source record identifiers and coordinates.
- Upstream cache, source request rate limiting, summary refresh throttling, and local-data fallback.
- Explicit source metadata and caveats in API responses.
- Backend unit tests for planners, upgrades, and trip calculations.

### Current gaps before production use

- No authentication, roles, tenancy, audit log, or saved-user scenarios.
- CORS is permissive in the included Render configuration.
- No external secret management requirement is shown because no private integration is configured.
- No scheduled, governed source refresh; snapshot age needs operational ownership.
- No tracing, structured metrics, uptime monitoring, error aggregation, or backup policy.
- No live station availability, payment, access, connector-status, routing, grid, land, or host-site data.
- No database migration framework or automated PostGIS environment.

## Production evolution plan

### Foundation

1. Replace checked-in operational data with versioned ingestion jobs, immutable extracts, provenance IDs, validation reports, and refresh alerts.
2. Deploy PostgreSQL/PostGIS with migrations; load authoritative state/district boundaries and spatial indexes.
3. Centralize configuration, lock runtime dependencies, restrict CORS, and introduce secrets management.

### Decision quality

4. Add verified demand layers: registrations, population, road traffic, fleet patterns, land use, grid capacity, and host readiness.
5. Integrate a licensed routing engine and real charger status where agreements allow it.
6. Replace district-package heuristics with calibrated demand forecasts and an auditable multi-objective optimizer; keep user assumptions and result versions persistently.

### Product operations

7. Add identities, role-based policy, saved scenarios, export governance, audit history, monitoring, and automated end-to-end tests.
8. Build a release pipeline with database migrations, source-contract tests, security scanning, backups, and rollback procedures.

## Non-negotiable interpretation rules

- A source directory row is not proof of a working, accessible, or available charger.
- A 100-row page or first-page corridor sample is not a complete geographic inventory.
- A station-count score is not geographic access, demand, charger capacity, equity, or financial viability.
- A candidate site produced by a planner is an opportunity hypothesis, not a permitted or validated location.
- A representative corridor is not a navigable route or a safety-critical travel recommendation.

These rules preserve the project’s principal design value: explainable exploration without overstating what the data can establish.
