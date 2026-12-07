# Phase 3.1 candidate-site reliability

## Retrieval and cache

`POST /api/v1/projects/{project_id}/gis/candidates/refresh` refreshes only the current analysis's candidate pipeline. It uses the saved boundary, H3 cells, weights and demand context. It does not import VAHAN data, edit project inputs or recompute gap cells. The endpoint requires project edit access and rejects a project whose current geography differs from the analysis boundary.

The OSM client makes at most two attempts against `GIS_OVERPASS_URL` (default `https://overpass-api.de/api/interpreter`), with a short backoff, followed by one attempt against `GIS_OVERPASS_ALTERNATE_URL` when configured. The narrower fuel/transport query is used if the broader district query fails. Page-load GET requests never contact Overpass. Repeated candidate refreshes within 60 seconds reuse the last successful snapshot; a failed refresh without a snapshot is not immediately retried.

Every successful POI use creates a project/geography-scoped row in `project_gis_poi_snapshots` with the normalized OSM objects, query hash, source timestamp, feature count and live/cached/stale status. A failed request without a usable cache creates a failed row with an error reason. Previous successful rows remain intact. The local file cache and the checked-in Belagavi OSM snapshot remain usable; the database cache also survives the loss of a host's local file cache. A snapshot older than 30 days is labeled stale. `GET /api/v1/projects/{project_id}/gis/source-status` reports the boundary, charger directory, POI source, candidate status and last update without making a network request.

## Candidate persistence

Only real OSM points inside the selected polygon can become algorithm-generated candidate sites. The scoring service deduplicates OSM type/ID and excludes points too close to known chargers or another accepted site. The default separation thresholds are 0.3 km from a charger and 0.5 km between candidates; `GIS_MIN_CHARGER_SEPARATION_KM` and `GIS_MIN_CANDIDATE_SPACING_KM` can set values from 0 to 5 km. H3 centroids are gap-screening cells only and never become POI candidates.

A refresh updates existing source-identified rows in place and adds only newly seen OSM objects. Officer status and notes remain unchanged. Missing OSM objects become inactive and retain their last-seen source timestamp. Officer manual sites remain active even if OSM is unavailable. A full new GIS analysis version for the same boundary carries forward officer manual sites, shortlisted/rejected decisions and notes; absent OSM sites are copied as inactive. Historical analysis versions remain readable. Candidate-only refreshes are audited and update the latest analysis's candidate metadata without changing its boundary or gap cells.

The UI shows live/cached/stale/unavailable source status, snapshot ID and retrieval time. Inactive candidates are grey and clearly labeled. Known chargers remain a separate blue directory layer. Source outages with no valid POI snapshot generate zero new POI candidates and never invent coordinates.

## Limits

Public Overpass instances can be overloaded; the retry action cannot guarantee that new candidate sites appear. A production deployment should configure a reliable Overpass-compatible endpoint and durable database storage. OSM POIs and directory chargers require field verification for site access, electrical capacity and operating status. A successful OSM query with no eligible sites can legitimately return zero candidates.
