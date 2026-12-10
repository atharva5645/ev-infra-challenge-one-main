"""Route-to-station spatial matching, coordinate cleaning, connector normalization, and debug stats."""
from __future__ import annotations

import asyncio
import logging
import math
import os
import time
from typing import Any, Sequence

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import ChargerUnified, District, State


logger = logging.getLogger(__name__)

STATION_STATUS_LABEL = "Directory record (live status unavailable)"
AUTO_FALLBACK_DETOUR_KM = 10.0

# Canonical connector mapping covering DB values + common variants.
# Observed DB values: CCS2, BHARAT_AC001, LEV_AC, TYPE2_AC, LEV_DC, BHARAT_DC001, CHADEMO.
_CANONICAL_CONNECTORS: dict[str, str] = {
    "ccs": "CCS2",
    "ccs2": "CCS2",
    "combo": "CCS2",
    "ccscombo2": "CCS2",
    "chademo": "CHADEMO",
    "type2": "TYPE2",
    "type2ac": "TYPE2",
    "mennekes": "TYPE2",
    "gbt": "GBT",
    "gbtdc": "GBT",
    "gbtac": "GBT",
    "bharatac001": "AC001",
    "ac001": "AC001",
    "bharatdc001": "DC001",
    "dc001": "DC001",
    "levac": "LEV_AC",
    "levdc": "LEV_DC",
}

_DC_CANONICAL = {"CCS2", "CHADEMO", "DC001", "LEV_DC", "GBT"}


def haversine_km(first: tuple[float, float], second: tuple[float, float]) -> float:
    lat1, lon1 = map(math.radians, first)
    lat2, lon2 = map(math.radians, second)
    dlat, dlon = lat2 - lat1, lon2 - lon1
    a = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 6371.0088 * 2 * math.asin(math.sqrt(min(1.0, max(0.0, a))))


def clean_lat_lon(raw_lat: Any, raw_lon: Any) -> tuple[float, float] | None:
    """Validate and normalize (lat, lon) coordinates; fixes swapped India coords and rejects zeros/nulls."""
    if raw_lat is None or raw_lon is None:
        return None
    try:
        lat = float(str(raw_lat).strip())
        lon = float(str(raw_lon).strip())
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(lat) and math.isfinite(lon)):
        return None
    if lat == 0.0 or lon == 0.0:
        return None
    # Detect swapped (lon, lat) inside India's distinct latitude (5..39) vs longitude (66..99) boxes.
    if 66.0 <= lat <= 99.0 and 5.0 <= lon <= 39.0:
        lat, lon = lon, lat
    if not (5.0 <= lat <= 39.0 and 66.0 <= lon <= 99.0):
        return None
    return (lat, lon)


def normalize_polyline_coords(
    geometry: Sequence[Sequence[float]],
    *,
    is_geojson: bool = False,
) -> list[tuple[float, float]]:
    """Convert either [(lat, lon), ...] or GeoJSON [[lon, lat], ...] into [(lat, lon), ...]."""
    points: list[tuple[float, float]] = []
    for pt in geometry:
        if len(pt) < 2:
            continue
        a, b = float(pt[0]), float(pt[1])
        if not (math.isfinite(a) and math.isfinite(b)):
            continue
        lat, lon = (b, a) if is_geojson else (a, b)
        # Auto-correct if caller passed GeoJSON [lng, lat] in India bounds without flag.
        if not is_geojson and 66.0 <= lat <= 99.0 and 5.0 <= lon <= 39.0:
            lat, lon = lon, lat
        points.append((lat, lon))
    return points


def normalize_connector_token(raw: str | None) -> str | None:
    if not raw:
        return None
    cleaned = "".join(ch for ch in str(raw).casefold() if ch.isalnum())
    if not cleaned or cleaned in {"unknown", "notspecified", "na", "none", "other"}:
        return None
    if cleaned in _CANONICAL_CONNECTORS:
        return _CANONICAL_CONNECTORS[cleaned]
    for key, canonical in _CANONICAL_CONNECTORS.items():
        if key in cleaned:
            return canonical
    return cleaned.upper()


def extract_canonical_connectors(station: dict[str, Any]) -> set[str]:
    found: set[str] = set()
    for item in station.get("standards") or []:
        tok = normalize_connector_token(str(item))
        if tok:
            found.add(tok)
    if not found:
        tok = normalize_connector_token(str(station.get("charger_type") or ""))
        if tok and tok not in {"AC", "DC", "DCFAST"}:
            found.add(tok)
    return found


def polyline_cumulative_km(geometry: list[tuple[float, float]]) -> list[float]:
    cumulative = [0.0]
    for a, b in zip(geometry, geometry[1:]):
        cumulative.append(cumulative[-1] + haversine_km(a, b))
    return cumulative


def extract_route_segment(
    geometry: list[tuple[float, float]],
    start_km: float,
    end_km: float,
    total_distance_km: float | None = None,
) -> list[tuple[float, float]]:
    """Slice road polyline points between start_km and end_km along the route."""
    if len(geometry) < 2:
        return list(geometry)
    cum = polyline_cumulative_km(geometry)
    raw_total = cum[-1]
    if raw_total <= 0:
        return list(geometry)
    scale = (total_distance_km / raw_total) if (total_distance_km and total_distance_km > 0) else 1.0
    scaled = [d * scale for d in cum]

    def _interp(target: float) -> tuple[float, float]:
        if target <= 0:
            return geometry[0]
        if target >= scaled[-1]:
            return geometry[-1]
        for idx in range(len(scaled) - 1):
            d0, d1 = scaled[idx], scaled[idx + 1]
            if d0 <= target <= d1:
                frac = (target - d0) / (d1 - d0) if d1 > d0 else 0.0
                p0, p1 = geometry[idx], geometry[idx + 1]
                return (round(p0[0] + frac * (p1[0] - p0[0]), 6), round(p0[1] + frac * (p1[1] - p0[1]), 6))
        return geometry[-1]

    points: list[tuple[float, float]] = [_interp(start_km)]
    for pt, d in zip(geometry, scaled):
        if start_km < d < end_km:
            points.append(pt)
    points.append(_interp(end_km))
    return points


def _precompute_segments(
    pts: list[tuple[float, float]],
    *,
    route_distance_km: float | None = None,
    pad_lat: float = 0.0,
    pad_lon: float = 0.0,
) -> list[tuple[float, float, float, float, tuple[float, float], tuple[float, float], float, float, float]]:
    cum = polyline_cumulative_km(pts)
    raw_total = cum[-1]
    scale = (route_distance_km / raw_total) if (route_distance_km and route_distance_km > 0 and raw_total > 0) else 1.0
    segments = []
    for idx, (start, end) in enumerate(zip(pts, pts[1:])):
        seg_km = cum[idx + 1] - cum[idx]
        s_min_lat = min(start[0], end[0]) - pad_lat
        s_max_lat = max(start[0], end[0]) + pad_lat
        s_min_lon = min(start[1], end[1]) - pad_lon
        s_max_lon = max(start[1], end[1]) + pad_lon
        segments.append((s_min_lat, s_max_lat, s_min_lon, s_max_lon, start, end, seg_km, cum[idx], scale))
    return segments


def _project_with_segments(
    latitude: float,
    longitude: float,
    segments: list[tuple[float, float, float, float, tuple[float, float], tuple[float, float], float, float, float]],
) -> tuple[float, float]:
    best_lateral = float("inf")
    best_progress = 0.0
    for s_min_lat, s_max_lat, s_min_lon, s_max_lon, start, end, seg_km, cum_km, scale in segments:
        if not (s_min_lat <= latitude <= s_max_lat and s_min_lon <= longitude <= s_max_lon):
            continue
        mean_lat_rad = math.radians((start[0] + end[0] + latitude) / 3.0)
        km_per_lon = 111.32 * max(0.1, math.cos(mean_lat_rad))
        dx = (end[1] - start[1]) * km_per_lon
        dy = (end[0] - start[0]) * 111.32
        px = (longitude - start[1]) * km_per_lon
        py = (latitude - start[0]) * 111.32
        length_sq = dx * dx + dy * dy
        fraction = 0.0 if length_sq == 0 else min(1.0, max(0.0, (px * dx + py * dy) / length_sq))
        closest = (start[0] + fraction * (end[0] - start[0]), start[1] + fraction * (end[1] - start[1]))
        lateral = haversine_km((latitude, longitude), closest)
        if lateral < best_lateral:
            best_lateral = lateral
            best_progress = (cum_km + seg_km * fraction) * scale
    return best_lateral, best_progress


def project_point_to_polyline(
    latitude: float,
    longitude: float,
    geometry: list[tuple[float, float]],
    *,
    route_distance_km: float | None = None,
) -> tuple[float, float]:
    """Point-to-SEGMENT projection using local equirectangular coordinates + haversine distance.

    Handles arbitrarily long straight segments (never vertex-only distance).
    Returns (detour_km, distance_along_route_km).
    """
    if len(geometry) < 2:
        if not geometry:
            return float("inf"), 0.0
        return haversine_km((latitude, longitude), geometry[0]), 0.0

    segments = _precompute_segments(geometry, route_distance_km=route_distance_km, pad_lat=100.0, pad_lon=100.0)
    return _project_with_segments(latitude, longitude, segments)


def _is_dc_station(station: dict[str, Any], canonical_connectors: set[str]) -> bool:
    ctype = str(station.get("charger_type") or "").casefold()
    if "dc" in ctype:
        return True
    power = station.get("power_kw")
    if isinstance(power, (int, float)) and power >= 15.0:
        return True
    return bool(canonical_connectors & _DC_CANONICAL)


def station_row_to_dict(row: ChargerUnified) -> dict[str, Any]:
    return {
        "id": row.source_id or f"evs_{row.charger_id}",
        "name": row.station_name,
        "latitude": row.latitude,
        "longitude": row.longitude,
        "state": row.state_name or "",
        "district": row.district_name or "District unavailable",
        "city": row.city_name,
        "operator": row.operator,
        "address": row.address,
        "charger_type": row.charger_type or "Not specified",
        "standards": list(row.standards or []),
        "power_kw": float(row.power_kw) if row.power_kw is not None else None,
        "total_chargers": int(row.total_chargers or 1),
        "total_connectors": int(row.total_connectors or 1),
        "vehicle_classes": list(row.vehicle_classes or []),
        "supported_vehicle_classes": list(row.supported_vehicle_classes or []),
        "source": row.source_name,
        "snapshot_date": "2025-10-26",
        "status": STATION_STATUS_LABEL,
    }


async def load_stations_in_route_bbox(
    db: AsyncSession,
    geometry: Sequence[Sequence[float]],
    max_detour_km: float,
    *,
    is_geojson: bool = False,
) -> tuple[list[dict[str, Any]], int]:
    """Query stations from SQL using a bounding-box prefilter around the route.

    Expands bbox at least to AUTO_FALLBACK_DETOUR_KM (10 km) so fallback searches
    for empty highway stretches do not require a second DB round-trip.
    Returns (stations_in_bbox, total_stations_in_db).
    """
    pts = normalize_polyline_coords(geometry, is_geojson=is_geojson)
    total_db = int((await db.execute(select(func.count(ChargerUnified.charger_id)))).scalar_one() or 0)
    if not pts:
        return [], total_db

    search_km = max(max_detour_km, AUTO_FALLBACK_DETOUR_KM)
    lats = [pt[0] for pt in pts]
    lons = [pt[1] for pt in pts]
    # 1 deg latitude ~ 111 km; at India latitudes cos(lat) >= 0.77 -> ~85 km/deg lon.
    lat_pad = search_km / 100.0 + 0.05
    lon_pad = search_km / 75.0 + 0.05
    min_lat, max_lat = min(lats) - lat_pad, max(lats) + lat_pad
    min_lon, max_lon = min(lons) - lon_pad, max(lons) + lon_pad

    rows = (
        await db.execute(
            select(ChargerUnified).where(
                ChargerUnified.latitude >= min_lat,
                ChargerUnified.latitude <= max_lat,
                ChargerUnified.longitude >= min_lon,
                ChargerUnified.longitude <= max_lon,
            )
        )
    ).scalars().all()
    return [station_row_to_dict(row) for row in rows], total_db


_UPSTREAM_SYNC_CACHE: dict[str, float] = {}
_UPSTREAM_SYNC_TTL = 3600.0
_UPSTREAM_BASE_URL = os.getenv("UPSTREAM_CHARGER_API_URL", "https://ev-charging-stations-api.vercel.app").rstrip("/")


def _sample_route_points(pts: list[tuple[float, float]], interval_km: float = 45.0, max_points: int = 16) -> list[tuple[float, float]]:
    if len(pts) < 2:
        return list(pts)
    cum = polyline_cumulative_km(pts)
    total = cum[-1]
    step = max(interval_km, total / max(1, max_points - 1))
    samples: list[tuple[float, float]] = []
    next_km = 0.0
    for pt, km in zip(pts, cum):
        if km >= next_km:
            samples.append(pt)
            next_km += step
    if samples[-1] != pts[-1]:
        samples.append(pts[-1])
    return samples[:max_points]


def _normalize_upstream_vehicle(raw_classes: list[str]) -> list[str]:
    result: list[str] = []
    for c in raw_classes:
        if c == "two_three_wheeler":
            for item in ("2W", "3W"):
                if item not in result:
                    result.append(item)
        elif c in ("car", "4W") and "4W" not in result:
            result.append("4W")
        elif c == "bus" and "Bus" not in result:
            result.append("Bus")
    return sorted(result)


async def sync_route_stations_from_upstream(
    db: AsyncSession,
    geometry: Sequence[Sequence[float]],
    *,
    vehicle_class: str = "4W",
    is_geojson: bool = False,
) -> int:
    """Fetch stations from upstream /v1/stations/near along route sample points and persist into SQLite.

    Handles corridors like Pune-Satara-Karad-Kolhapur where the bundled snapshot is partial.
    Skips silently when disabled, inside pytest, or if upstream is unreachable.
    """
    if os.getenv("TRIP_UPSTREAM_SYNC", "true").strip().lower() == "false":
        return 0
    if os.getenv("PYTEST_CURRENT_TEST"):
        return 0

    pts = normalize_polyline_coords(geometry, is_geojson=is_geojson)
    if len(pts) < 2:
        return 0

    upstream_vehicle = "car" if vehicle_class == "4W" else "two_three_wheeler"
    samples = _sample_route_points(pts)
    now = time.monotonic()
    pending: list[tuple[float, float, str]] = []
    for lat, lon in samples:
        key = f"{lat:.1f},{lon:.1f}:{upstream_vehicle}"
        ts = _UPSTREAM_SYNC_CACHE.get(key)
        if ts is None or now - ts >= _UPSTREAM_SYNC_TTL:
            pending.append((lat, lon, key))

    if not pending:
        return 0

    batches: list[list[dict[str, Any]]] = []
    try:
        async with httpx.AsyncClient(
            base_url=_UPSTREAM_BASE_URL,
            timeout=httpx.Timeout(6.0, connect=3.0),
            headers={"User-Agent": "EVInfraMapIndia/1.0 (Trip route station sync)"},
        ) as client:
            sem = asyncio.Semaphore(6)

            async def _fetch(lat: float, lon: float, cache_key: str) -> list[dict[str, Any]]:
                async with sem:
                    resp = await client.get(
                        "/v1/stations/near",
                        params={
                            "lat": round(lat, 4),
                            "lng": round(lon, 4),
                            "radius": 30,
                            "limit": 100,
                            "vehicle": upstream_vehicle,
                        },
                    )
                    if resp.status_code == 200:
                        _UPSTREAM_SYNC_CACHE[cache_key] = time.monotonic()
                        payload = resp.json()
                        if isinstance(payload, dict) and isinstance(payload.get("data"), list):
                            return payload["data"]
                    return []

            batches = await asyncio.gather(*[_fetch(la, lo, k) for la, lo, k in pending])
    except Exception as exc:
        logger.debug("Upstream route station sync skipped (%s)", exc)
        return 0

    candidates: dict[str, dict[str, Any]] = {}
    for batch in batches:
        for raw in batch:
            if not isinstance(raw, dict):
                continue
            sid = str(raw.get("id") or "").strip()
            if not sid or sid in candidates:
                continue
            cleaned = clean_lat_lon(raw.get("latitude"), raw.get("longitude"))
            if cleaned is None:
                continue
            candidates[sid] = {**raw, "_lat": cleaned[0], "_lon": cleaned[1]}

    if not candidates:
        return 0

    existing_ids = set(
        (
            await db.execute(
                select(ChargerUnified.source_id).where(ChargerUnified.source_id.in_(list(candidates.keys())))
            )
        )
        .scalars()
        .all()
    )
    to_insert = [item for sid, item in candidates.items() if sid not in existing_ids]
    if not to_insert:
        return 0

    state_rows = (await db.execute(select(State))).scalars().all()
    state_map = {s.state_name.casefold(): s.state_code for s in state_rows}
    district_rows = (await db.execute(select(District))).scalars().all()
    district_map = {(d.state_code, d.district_name.casefold()): d.district_code for d in district_rows}
    used_district_codes = {d.district_code for d in district_rows}

    added = 0
    for st in to_insert:
        s_name = str(st.get("state") or "").strip() or "India"
        st_code = state_map.get(s_name.casefold())
        if not st_code:
            st_code = s_name[:2].upper()
            if st_code in {s.state_code for s in state_rows}:
                st_code = f"{st_code[0]}{len(state_rows) % 10}"
            new_st = State(state_code=st_code, state_name=s_name, stations_count=0, chargers_count=0, dc_stations_count=0)
            db.add(new_st)
            state_rows.append(new_st)
            state_map[s_name.casefold()] = st_code
            await db.flush()

        d_name = str(st.get("district") or st.get("city") or "General").strip()
        d_code = district_map.get((st_code, d_name.casefold()))
        if not d_code:
            base_slug = "".join(ch for ch in d_name if ch.isalnum()).upper()[:8] or "GEN"
            d_code = f"{st_code}-{base_slug}-{abs(hash((st_code, d_name.casefold()))) % 1000000:06d}"
            while d_code in used_district_codes:
                d_code = f"{st_code}-{base_slug[:5]}-{len(used_district_codes)}"
            used_district_codes.add(d_code)
            district_map[(st_code, d_name.casefold())] = d_code
            new_dist = District(district_code=d_code, state_code=st_code, district_name=d_name, station_count=1, city_count=1)
            db.add(new_dist)
            await db.flush()

        currents = st.get("currents") or []
        max_kw = st.get("max_power_kw")
        ch_type = "DC fast" if ("DC" in currents or (isinstance(max_kw, (int, float)) and max_kw >= 15)) else "AC"
        raw_classes = list(st.get("vehicle_classes") or [])
        supp_classes = _normalize_upstream_vehicle(raw_classes)
        addr = st.get("address") or st.get("city") or st.get("operator") or f"Station {st['id']}"

        db.add(
            ChargerUnified(
                source_id=str(st["id"]),
                station_name=str(addr)[:200],
                district_code=d_code,
                state_name=s_name,
                district_name=d_name,
                city_name=st.get("city"),
                operator=st.get("operator"),
                address=st.get("address"),
                latitude=st["_lat"],
                longitude=st["_lon"],
                charger_type=ch_type,
                standards=list(st.get("standards") or []),
                power_kw=float(max_kw) if isinstance(max_kw, (int, float)) else None,
                total_chargers=int(st.get("total_chargers") or 1),
                total_connectors=int(st.get("total_connectors") or 1),
                vehicle_classes=raw_classes,
                supported_vehicle_classes=supp_classes,
                source_name="EV Public Charging Stations Data till 26th October 2025",
                confidence_score=0.92,
            )
        )
        added += 1

    if added:
        try:
            await db.commit()
            logger.info("Synced %d corridor stations from upstream API into local DB.", added)
        except Exception as exc:
            await db.rollback()
            logger.debug("Corridor station DB commit skipped (%s)", exc)
            return 0
    return added


def match_stations_along_route(
    stations: list[dict[str, Any]],
    geometry: Sequence[Sequence[float]],
    *,
    route_distance_km: float | None = None,
    max_detour_km: float = 5.0,
    vehicle_class: str = "4W",
    charger_preference: str = "ac_allowed",
    connector_type: str | None = None,
    min_power_kw: float | None = None,
    is_geojson: bool = False,
    total_stations_in_db: int | None = None,
    auto_expand_detour: bool = True,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Match and filter stations along a road polyline with stage-by-stage debug counts."""
    pts = normalize_polyline_coords(geometry, is_geojson=is_geojson)
    debug: dict[str, int] = {
        "total_stations_in_db": total_stations_in_db if total_stations_in_db is not None else len(stations),
        "invalid_coords_skipped": 0,
        "inside_route_bbox": 0,
        "within_detour": 0,
        "after_connector_filter": 0,
        "after_min_power_filter": 0,
        "after_status_filter": 0,
        "auto_fallback_added": 0,
    }
    if len(pts) < 2:
        return [], debug

    fallback_km = max(max_detour_km, AUTO_FALLBACK_DETOUR_KM) if auto_expand_detour else max_detour_km
    lats = [pt[0] for pt in pts]
    lons = [pt[1] for pt in pts]
    lat_pad = fallback_km / 100.0 + 0.05
    lon_pad = fallback_km / 75.0 + 0.05
    min_lat, max_lat = min(lats) - lat_pad, max(lats) + lat_pad
    min_lon, max_lon = min(lons) - lon_pad, max(lons) + lon_pad
    segments = _precompute_segments(pts, route_distance_km=route_distance_km, pad_lat=lat_pad, pad_lon=lon_pad)

    wanted_connector = normalize_connector_token(connector_type)
    in_fallback_candidates: list[dict[str, Any]] = []
    primary_matches: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for station in stations:
        sid = str(station.get("id") or "")
        if not sid or sid in seen_ids:
            continue
        cleaned = clean_lat_lon(station.get("latitude"), station.get("longitude"))
        if cleaned is None:
            debug["invalid_coords_skipped"] += 1
            continue
        lat, lon = cleaned
        if not (min_lat <= lat <= max_lat and min_lon <= lon <= max_lon):
            continue
        debug["inside_route_bbox"] += 1

        detour_km, along_km = _project_with_segments(lat, lon, segments)
        if detour_km > fallback_km:
            continue

        seen_ids.add(sid)
        canonical_connectors = extract_canonical_connectors(station)
        unverified_connector = len(canonical_connectors) == 0

        supported = list(station.get("supported_vehicle_classes") or [])
        compatibility = (
            "Compatible" if vehicle_class in supported else "Unknown" if not supported else "Not listed"
        )
        dc_ok = True if charger_preference != "dc_fast_only" else (
            unverified_connector or _is_dc_station(station, canonical_connectors)
        )
        # Only exclude on connector when user picked a specific connector AND station has known, different connectors.
        if wanted_connector and not unverified_connector:
            conn_ok = wanted_connector in canonical_connectors
        else:
            conn_ok = True

        power_val = station.get("power_kw")
        power_ok = True
        if min_power_kw is not None and min_power_kw > 0:
            power_ok = isinstance(power_val, (int, float)) and power_val >= min_power_kw

        status_str = str(station.get("status") or STATION_STATUS_LABEL)
        status_ok = status_str.strip().lower() not in {"offline", "out_of_service", "decommissioned"}
        class_ok = compatibility != "Not listed"

        record = {
            "id": sid,
            "name": station.get("name") or station.get("operator") or sid,
            "latitude": lat,
            "longitude": lon,
            "state": station.get("state") or "",
            "district": station.get("district") or "District unavailable",
            "operator": station.get("operator"),
            "charger_type": station.get("charger_type") or "Not specified",
            "standards": list(station.get("standards") or []),
            "canonical_connectors": sorted(canonical_connectors),
            "unverified_connector": unverified_connector,
            "power_kw": float(power_val) if isinstance(power_val, (int, float)) else None,
            "total_chargers": int(station.get("total_chargers") or 1),
            "total_connectors": int(station.get("total_connectors") or 1),
            "supported_vehicle_classes": supported,
            "compatibility_status": compatibility,
            "matches_preference": class_ok and dc_ok and conn_ok and power_ok and status_ok,
            "detour_fallback": detour_km > max_detour_km,
            "source": station.get("source") or "BEE Public EV Charging Stations Directory",
            "snapshot_date": station.get("snapshot_date") or "2025-10-26",
            "status": status_str,
            "distance_along_route_km": round(along_km, 2),
            "detour_km": round(detour_km, 2),
            "_dc_ok": dc_ok,
            "_conn_ok": conn_ok,
            "_power_ok": power_ok,
            "_status_ok": status_ok,
            "_class_ok": class_ok,
        }
        if detour_km <= max_detour_km:
            primary_matches.append(record)
        else:
            in_fallback_candidates.append(record)

    # Automatic fallback up to 10 km for sections that have no primary match (or entire route empty).
    final_records = list(primary_matches)
    if auto_expand_detour and in_fallback_candidates and fallback_km > max_detour_km:
        usable_primary_kms = sorted(
            r["distance_along_route_km"] for r in primary_matches if r["matches_preference"]
        )
        effective_dist = route_distance_km or (polyline_cumulative_km(pts)[-1])
        uncovered_spans: list[tuple[float, float]] = []
        if not usable_primary_kms:
            uncovered_spans.append((0.0, effective_dist + 1.0))
        else:
            anchors = [0.0] + usable_primary_kms + [effective_dist]
            for a, b in zip(anchors, anchors[1:]):
                if b - a > 40.0:
                    uncovered_spans.append((a + 5.0, b - 5.0))
        for cand in in_fallback_candidates:
            km = cand["distance_along_route_km"]
            if any(lo <= km <= hi for lo, hi in uncovered_spans):
                final_records.append(cand)
                debug["auto_fallback_added"] += 1

    # Populate stage counts across final matched set
    debug["within_detour"] = len(final_records)
    after_conn = [r for r in final_records if r["_conn_ok"] and r["_dc_ok"] and r["_class_ok"]]
    debug["after_connector_filter"] = len(after_conn)
    after_power = [r for r in after_conn if r["_power_ok"]]
    debug["after_min_power_filter"] = len(after_power)
    after_status = [r for r in after_power if r["_status_ok"]]
    debug["after_status_filter"] = len(after_status)

    cleaned_records = [
        {k: v for k, v in rec.items() if not k.startswith("_")}
        for rec in final_records
    ]
    cleaned_records.sort(
        key=lambda item: (item["distance_along_route_km"], item["detour_km"], item["name"].casefold())
    )
    logger.debug("Trip station match debug counts: %s", debug)
    return cleaned_records, debug
