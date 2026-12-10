"""Bounded, cached OpenStreetMap screening layers for a selected Indian area."""
import asyncio
import hashlib
import json
import math
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
from shapely.geometry import LineString, Point, mapping

from app.services.gis_geography import DATA, OSM_FILE, load_osm_snapshot

OVERPASS_URL = os.getenv("GIS_OVERPASS_URL", "https://overpass-api.de/api/interpreter")
OVERPASS_ALTERNATE_URL = os.getenv("GIS_OVERPASS_ALTERNATE_URL", "").strip()
CACHE = DATA / "osm_cache"
MAX_RESPONSE_BYTES = 15_000_000
FRESHNESS_DAYS = 30
QUERY_VERSION = "candidate-poi-v2"


def empty_snapshot(boundary_file: dict, reason: str = "No cached OSM layers for this geography.") -> dict:
    return {"metadata": {"source": "OpenStreetMap via Overpass API", "license": "ODbL",
                         "api_url": OVERPASS_URL, "retrieved_at": "unavailable",
                         "boundary_shape_id": boundary_file["metadata"]["shape_id"],
                         "poi_coverage": reason, "road_coverage": reason,
                         "poi_coordinate_method": "OSM node coordinates or Overpass way/relation bounding-box centers; site access requires verification.",
                         "poi_count": 0, "road_segment_count": 0}, "pois": [], "roads": []}


def _cached(boundary_file: dict) -> dict | None:
    shape_id = boundary_file["metadata"]["shape_id"]
    if shape_id == "76128533B74319098136622" and OSM_FILE.exists():
        return load_osm_snapshot()
    path = CACHE / f"{shape_id}.json"
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("metadata", {}).get("boundary_shape_id") != shape_id:
        raise ValueError("Cached OSM layers do not match the selected boundary.")
    if not data.get("pois"):
        return None
    return data


async def _overpass(client: httpx.AsyncClient, query: str, endpoint: str = OVERPASS_URL) -> dict:
    response = await client.post(endpoint, data={"data": query})
    response.raise_for_status()
    if len(response.content) > MAX_RESPONSE_BYTES:
        raise ValueError("OSM response exceeded the 15 MB screening limit.")
    data = response.json()
    if not isinstance(data, dict):
        raise ValueError("OSM response was not a JSON object.")
    if data.get("remark"):
        raise ValueError(f"Overpass query incomplete: {str(data['remark'])[:160]}")
    if not isinstance(data.get("elements"), list):
        raise ValueError("OSM response did not contain mapped objects.")
    return data


def _cache_status(snapshot: dict) -> str:
    try:
        retrieved = datetime.fromisoformat(snapshot["metadata"]["retrieved_at"].replace("Z", "+00:00"))
        if datetime.now(timezone.utc) - retrieved.astimezone(timezone.utc) > timedelta(days=FRESHNESS_DAYS):
            return "stale_snapshot"
    except (KeyError, TypeError, ValueError):
        return "stale_snapshot"
    return "cached_snapshot"


async def _fetch_with_retry(client: httpx.AsyncClient, query: str) -> tuple[dict, str]:
    error: Exception | None = None
    for attempt in range(2):
        try:
            return await _overpass(client, query), OVERPASS_URL
        except (httpx.HTTPError, ValueError, json.JSONDecodeError) as exc:
            error = exc
            if attempt == 0:
                await asyncio.sleep(.4)
    if OVERPASS_ALTERNATE_URL and OVERPASS_ALTERNATE_URL != OVERPASS_URL:
        try:
            return await _overpass(client, query, OVERPASS_ALTERNATE_URL), OVERPASS_ALTERNATE_URL
        except (httpx.HTTPError, ValueError, json.JSONDecodeError) as exc:
            error = exc
    assert error is not None
    raise error


async def get_osm_snapshot(boundary_file: dict, boundary, *, fetch: bool = False,
                           refresh: bool = False) -> tuple[dict, str]:
    cached = None
    try:
        cached = _cached(boundary_file)
    except (OSError, ValueError, json.JSONDecodeError):
        pass
    if cached is not None and not refresh:
        cache_status = _cache_status(cached)
        if not (fetch and cache_status == "stale_snapshot"):
            return cached, cache_status
    if not fetch:
        return empty_snapshot(boundary_file), "osm_snapshot_unavailable"

    west, south, east, north = boundary.bounds
    bbox = f"{south:.6f},{west:.6f},{north:.6f},{east:.6f}"
    poi_query = (f'[out:json][timeout:45][bbox:{bbox}];('
                 'nwr["amenity"~"^(fuel|parking|bus_station|hospital|marketplace)$"];'
                 'nwr["shop"="mall"];nwr["railway"="station"];nwr["highway"="services"];);out center;')
    fuel_query = (f'[out:json][timeout:35][bbox:{bbox}];('
                  'nwr["amenity"="fuel"];nwr["amenity"="bus_station"];nwr["railway"="station"];);out center;')
    road_query = (f'[out:json][timeout:35][bbox:{bbox}];('
                  'way["highway"~"^(motorway|trunk|primary)$"];);out geom;')
    query_hash = hashlib.sha256(f"{QUERY_VERSION}:{boundary_file['metadata']['shape_id']}:{bbox}:{poi_query}:{fuel_query}".encode()).hexdigest()
    headers = {"User-Agent": "EVInfraMapIndia/2.0 (GIS planning; OpenStreetMap attribution in app)"}
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(55, connect=8), headers=headers) as client:
            area = (east - west) * (north - south)
            poi_coverage = "Selected mapped transport, fuel, parking, retail, and hospital POIs inside the source polygon."
            try:
                poi_response, poi_endpoint = await _fetch_with_retry(client, poi_query if area <= 8 else fuel_query)
                if not poi_response["elements"] and area <= 8:
                    poi_response, poi_endpoint = await _fetch_with_retry(client, fuel_query)
                    poi_coverage = "Mapped fuel, bus station, and railway POIs only; broader query returned no usable objects."
                elif area > 8:
                    poi_coverage = "Mapped fuel, bus station, and railway POIs only; state-wide query is intentionally bounded."
            except (httpx.HTTPError, ValueError, json.JSONDecodeError):
                if area > 8:
                    raise
                poi_response, poi_endpoint = await _fetch_with_retry(client, fuel_query)
                poi_coverage = "Mapped fuel, bus station, and railway POIs only; broader query was unavailable."
            road_response = None
            road_error = None
            if area <= 8:
                try:
                    road_response, _ = await _fetch_with_retry(client, road_query)
                except (httpx.HTTPError, ValueError, json.JSONDecodeError) as exc:
                    road_error = type(exc).__name__
            else:
                road_error = "State bbox exceeds bounded road-query limit"
    except (httpx.HTTPError, ValueError, json.JSONDecodeError) as exc:
        if cached is not None:
            return cached, _cache_status(cached)
        return empty_snapshot(boundary_file, f"OSM fetch unavailable: {type(exc).__name__}"), "osm_snapshot_unavailable"

    pois = []
    seen = set()
    for item in poi_response["elements"]:
        if not isinstance(item, dict) or item.get("type") is None or item.get("id") is None:
            continue
        center = item.get("center") or item
        if not isinstance(center, dict):
            continue
        lat, lon = center.get("lat"), center.get("lon")
        object_id = f"{item.get('type')}/{item.get('id')}"
        if (not isinstance(lat, (int, float)) or not isinstance(lon, (int, float))
                or not math.isfinite(lat) or not math.isfinite(lon) or object_id in seen):
            continue
        if not boundary.covers(Point(lon, lat)):
            continue
        seen.add(object_id)
        tags = item.get("tags") if isinstance(item.get("tags"), dict) else {}
        pois.append({"osm_id": object_id, "latitude": lat, "longitude": lon,
                     "name": tags.get("name"), "amenity": tags.get("amenity"),
                     "shop": tags.get("shop"), "railway": tags.get("railway"),
                     "highway": tags.get("highway"), "ref": tags.get("ref")})
    roads = []
    if road_response is not None:
        for item in road_response["elements"]:
            if not isinstance(item, dict) or item.get("type") is None or item.get("id") is None:
                continue
            geometry = item.get("geometry")
            if not isinstance(geometry, list):
                continue
            points = [(point["lon"], point["lat"]) for point in geometry
                      if isinstance(point, dict) and isinstance(point.get("lon"), (int, float))
                      and isinstance(point.get("lat"), (int, float))
                      and math.isfinite(point["lon"]) and math.isfinite(point["lat"])]
            if len(points) < 2:
                continue
            clipped = LineString(points).intersection(boundary)
            if clipped.is_empty or clipped.length <= 0:
                continue
            tags = item.get("tags") if isinstance(item.get("tags"), dict) else {}
            roads.append({"osm_id": f"{item['type']}/{item['id']}",
                          "highway": tags.get("highway"),
                          "name": tags.get("name"),
                          "ref": tags.get("ref"),
                          "geometry": mapping(clipped.simplify(.00015, preserve_topology=True))})
    if not pois and road_response is None:
        if cached is not None:
            return cached, _cache_status(cached)
        return empty_snapshot(boundary_file, "OSM returned no usable mapped points or roads for this request."), "osm_snapshot_unavailable"
    snapshot = {"metadata": {
        "source": "OpenStreetMap via Overpass API", "license": "ODbL", "api_url": poi_endpoint,
        "query_hash": query_hash, "query_version": QUERY_VERSION,
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "osm_data_timestamp": poi_response.get("osm3s", {}).get("timestamp_osm_base"),
        "road_osm_data_timestamp": road_response.get("osm3s", {}).get("timestamp_osm_base") if road_response else None,
        "query_bbox": [south, west, north, east],
        "boundary_shape_id": boundary_file["metadata"]["shape_id"],
        "poi_coverage": poi_coverage,
        "road_coverage": "Mapped trunk and primary roads clipped to source polygon." if road_response else f"Road layer unavailable: {road_error}.",
        "poi_coordinate_method": "OSM node coordinates or Overpass way/relation bounding-box centers; exact site access requires field verification.",
        "poi_count": len(pois), "road_segment_count": len(roads),
    }, "pois": pois, "roads": roads}
    try:
        CACHE.mkdir(parents=True, exist_ok=True)
        path = CACHE / f"{boundary_file['metadata']['shape_id']}.json"
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(snapshot, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
        temporary.replace(path)
    except OSError:
        pass
    return snapshot, "fetched_snapshot" if road_response else "partial_snapshot"
