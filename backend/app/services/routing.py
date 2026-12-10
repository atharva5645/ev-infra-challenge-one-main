"""Road routing service with provider abstraction, caching, and retry."""
from __future__ import annotations

import asyncio
from collections import OrderedDict
import math
import os
import time
from typing import Any, Protocol

import httpx


DEFAULT_ROUTING_PROVIDER = "osrm"
DEFAULT_ROUTING_BASE_URL = "https://router.project-osrm.org"
CACHE_TTL_SECONDS = 1800.0
MAX_CACHE_ENTRIES = 256
MAX_ALTERNATIVES = 3


class RoutingError(Exception):
    """Raised when road routing fails; callers must never fall back to a straight line."""

    def __init__(self, message: str, status_code: int = 502) -> None:
        super().__init__(message)
        self.status_code = status_code


class RoutingProvider(Protocol):
    async def fetch_routes(
        self,
        origin_lat: float,
        origin_lon: float,
        dest_lat: float,
        dest_lon: float,
    ) -> list[dict[str, Any]]: ...


_route_cache: OrderedDict[str, tuple[float, list[dict[str, Any]]]] = OrderedDict()
_route_cache_lock = asyncio.Lock()


def clear_route_cache() -> None:
    """Clear the in-memory route cache (intended for tests)."""
    _route_cache.clear()


def _cache_key(provider: str, o_lat: float, o_lon: float, d_lat: float, d_lon: float) -> str:
    return f"{provider}:{o_lat:.4f},{o_lon:.4f}->{d_lat:.4f},{d_lon:.4f}"


class OsrmRoutingProvider:
    """OSRM HTTP routing client requesting full GeoJSON road geometry and alternatives."""

    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")

    async def fetch_routes(
        self,
        origin_lat: float,
        origin_lon: float,
        dest_lat: float,
        dest_lon: float,
    ) -> list[dict[str, Any]]:
        key = _cache_key("osrm", origin_lat, origin_lon, dest_lat, dest_lon)
        now = time.monotonic()

        async with _route_cache_lock:
            cached = _route_cache.get(key)
            if cached and now - cached[0] < CACHE_TTL_SECONDS:
                _route_cache.move_to_end(key)
                return [dict(route, geometry=list(route["geometry"])) for route in cached[1]]

        url = f"{self.base_url}/route/v1/driving/{origin_lon:.6f},{origin_lat:.6f};{dest_lon:.6f},{dest_lat:.6f}"
        params = {
            "geometries": "geojson",
            "overview": "full",
            "alternatives": "true",
            "steps": "false",
        }
        headers = {"User-Agent": "EVInfraMapIndia/1.0 (OSRM road router)", "Accept": "application/json"}

        payload: dict[str, Any] | None = None
        last_exc: Exception | None = None
        async with httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=5.0)) as client:
            for attempt in range(2):
                try:
                    response = await client.get(url, params=params, headers=headers)
                    response.raise_for_status()
                    data = response.json()
                    if not isinstance(data, dict):
                        raise RoutingError("Routing provider returned an unexpected response.", status_code=502)
                    payload = data
                    break
                except (httpx.TimeoutException, httpx.HTTPError, ValueError) as exc:
                    last_exc = exc
                    if attempt == 0:
                        await asyncio.sleep(0.35)

        if payload is None:
            if isinstance(last_exc, httpx.TimeoutException):
                raise RoutingError("Road routing timed out after retry. Please try again.", status_code=504) from last_exc
            if isinstance(last_exc, httpx.HTTPStatusError):
                raise RoutingError(
                    f"Road routing service returned HTTP {last_exc.response.status_code}.",
                    status_code=502,
                ) from last_exc
            raise RoutingError(
                "Road routing service is unreachable right now. Check connectivity or retry.",
                status_code=503,
            ) from last_exc

        if payload.get("code") != "Ok" or not isinstance(payload.get("routes"), list) or not payload["routes"]:
            msg = str(payload.get("message") or "No drivable road route was found between these locations.")
            raise RoutingError(msg, status_code=422)

        parsed_routes: list[dict[str, Any]] = []
        for idx, raw_route in enumerate(payload["routes"][:MAX_ALTERNATIVES], start=1):
            geom = raw_route.get("geometry") or {}
            coords = geom.get("coordinates") if isinstance(geom, dict) else None
            if not isinstance(coords, list) or len(coords) < 2:
                continue
            lat_lon: list[tuple[float, float]] = []
            for pt in coords:
                if isinstance(pt, (list, tuple)) and len(pt) >= 2:
                    lon_v, lat_v = float(pt[0]), float(pt[1])
                    if math.isfinite(lat_v) and math.isfinite(lon_v):
                        lat_lon.append((round(lat_v, 6), round(lon_v, 6)))
            if len(lat_lon) < 2:
                continue
            dist_m = float(raw_route.get("distance") or 0.0)
            dur_s = float(raw_route.get("duration") or 0.0)
            if dist_m <= 0:
                continue
            legs = raw_route.get("legs") if isinstance(raw_route.get("legs"), list) else []
            summary = ""
            if legs and isinstance(legs[0], dict):
                summary = str(legs[0].get("summary") or "").strip()
            fallback_label = "Primary Road Route" if idx == 1 else f"Alternative Route {idx}"
            parsed_routes.append({
                "id": f"route-{idx}",
                "summary": summary or fallback_label,
                "distance_km": round(dist_m / 1000.0, 2),
                "duration_min": round(dur_s / 60.0, 1),
                "geometry": lat_lon,
                "geojson": {"type": "LineString", "coordinates": [[lon, lat] for lat, lon in lat_lon]},
                "provider": "osrm",
            })

        if not parsed_routes:
            raise RoutingError("Routing provider returned routes without usable road geometry.", status_code=502)

        async with _route_cache_lock:
            _route_cache[key] = (time.monotonic(), parsed_routes)
            _route_cache.move_to_end(key)
            while len(_route_cache) > MAX_CACHE_ENTRIES:
                _route_cache.popitem(last=False)

        return [dict(route, geometry=list(route["geometry"])) for route in parsed_routes]


def get_routing_provider() -> RoutingProvider:
    provider = os.getenv("ROUTING_PROVIDER", DEFAULT_ROUTING_PROVIDER).strip().lower()
    base_url = os.getenv("ROUTING_BASE_URL", DEFAULT_ROUTING_BASE_URL).strip() or DEFAULT_ROUTING_BASE_URL
    if provider == "osrm":
        return OsrmRoutingProvider(base_url=base_url)
    raise RoutingError(f"Unsupported routing provider '{provider}'.", status_code=500)


async def fetch_road_routes(
    origin_lat: float,
    origin_lon: float,
    dest_lat: float,
    dest_lon: float,
) -> list[dict[str, Any]]:
    provider = get_routing_provider()
    return await provider.fetch_routes(origin_lat, origin_lon, dest_lat, dest_lon)
