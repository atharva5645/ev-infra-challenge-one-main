"""Geocoding proxy service (Nominatim default, provider-swappable, rate-limited & cached)."""
from __future__ import annotations

import asyncio
from collections import OrderedDict
import os
import time
from typing import Any, Protocol

import httpx


DEFAULT_GEOCODER_BASE_URL = "https://nominatim.openstreetmap.org"
DEFAULT_GEOCODER_USER_AGENT = "EVInfraMapIndia/1.0 (https://ev-infra-map-india.onrender.com)"
CACHE_TTL_SECONDS = 3600.0
MAX_CACHE_ENTRIES = 512
MIN_INTERVAL_SECONDS = 1.05


class GeocodingError(Exception):
    """Raised when the upstream geocoding provider fails or times out."""

    def __init__(self, message: str, status_code: int = 502) -> None:
        super().__init__(message)
        self.status_code = status_code


class GeocodingProvider(Protocol):
    async def search(self, query: str, *, limit: int = 5) -> list[dict[str, Any]]: ...


_cache: OrderedDict[str, tuple[float, list[dict[str, Any]]]] = OrderedDict()
_cache_lock = asyncio.Lock()
_rate_lock = asyncio.Lock()
_last_request_at = 0.0


def clear_geocode_cache() -> None:
    """Clear the in-memory geocode cache (intended for tests)."""
    _cache.clear()


def _normalize_nominatim_item(item: dict[str, Any]) -> dict[str, Any] | None:
    try:
        lat = float(item["lat"])
        lon = float(item["lon"])
    except (KeyError, TypeError, ValueError):
        return None
    if not (5.0 <= lat <= 39.0 and 66.0 <= lon <= 99.0):
        return None
    address = item.get("address") if isinstance(item.get("address"), dict) else {}
    display_name = str(item.get("display_name") or "").strip()
    short_parts = [
        str(
            item.get("name")
            or address.get("city")
            or address.get("town")
            or address.get("village")
            or address.get("suburb")
            or address.get("county")
            or ""
        ).strip(),
        str(address.get("state_district") or address.get("county") or "").strip(),
        str(address.get("state") or "").strip(),
    ]
    deduped: list[str] = []
    for part in short_parts:
        if part and part.casefold() not in {p.casefold() for p in deduped}:
            deduped.append(part)
    short_name = ", ".join(deduped) if deduped else display_name
    return {
        "place_id": str(item.get("place_id") or f"{lat:.5f},{lon:.5f}"),
        "display_name": display_name or short_name,
        "short_name": short_name,
        "latitude": round(lat, 6),
        "longitude": round(lon, 6),
        "state": address.get("state"),
        "district": address.get("state_district") or address.get("county"),
        "place_type": str(item.get("type") or item.get("addresstype") or "place"),
    }


class NominatimGeocodingProvider:
    """OpenStreetMap Nominatim geocoder restricted to India with 1 req/sec throttling."""

    def __init__(self, base_url: str, user_agent: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.user_agent = user_agent

    async def search(self, query: str, *, limit: int = 5) -> list[dict[str, Any]]:
        global _last_request_at
        normalized_q = " ".join(query.strip().split())
        cache_key = f"nominatim:{normalized_q.casefold()}:{limit}"
        now = time.monotonic()

        async with _cache_lock:
            cached = _cache.get(cache_key)
            if cached and now - cached[0] < CACHE_TTL_SECONDS:
                _cache.move_to_end(cache_key)
                return list(cached[1])

        async with _rate_lock:
            # Re-check cache after waiting on rate lock in case an earlier caller filled it.
            async with _cache_lock:
                cached = _cache.get(cache_key)
                if cached and time.monotonic() - cached[0] < CACHE_TTL_SECONDS:
                    _cache.move_to_end(cache_key)
                    return list(cached[1])

            elapsed = time.monotonic() - _last_request_at
            if _last_request_at > 0 and elapsed < MIN_INTERVAL_SECONDS:
                await asyncio.sleep(MIN_INTERVAL_SECONDS - elapsed)

            params = {
                "q": normalized_q,
                "format": "jsonv2",
                "addressdetails": "1",
                "countrycodes": "in",
                "limit": str(limit),
            }
            headers = {
                "User-Agent": self.user_agent,
                "Accept": "application/json",
                "Accept-Language": "en",
            }
            try:
                async with httpx.AsyncClient(timeout=httpx.Timeout(8.0, connect=4.0)) as client:
                    response = await client.get(f"{self.base_url}/search", params=params, headers=headers)
                    _last_request_at = time.monotonic()
                    response.raise_for_status()
                    payload = response.json()
            except httpx.TimeoutException as exc:
                _last_request_at = time.monotonic()
                raise GeocodingError("Location search timed out. Please retry in a moment.", status_code=504) from exc
            except httpx.HTTPStatusError as exc:
                _last_request_at = time.monotonic()
                status = 429 if exc.response.status_code == 429 else 502
                raise GeocodingError(
                    f"Location search service returned HTTP {exc.response.status_code}.",
                    status_code=status,
                ) from exc
            except (httpx.HTTPError, ValueError) as exc:
                _last_request_at = time.monotonic()
                raise GeocodingError("Location search service is currently unavailable.", status_code=503) from exc

        if not isinstance(payload, list):
            raise GeocodingError("Location search returned an unexpected response.", status_code=502)

        results: list[dict[str, Any]] = []
        for raw in payload:
            if isinstance(raw, dict):
                norm = _normalize_nominatim_item(raw)
                if norm:
                    results.append(norm)

        async with _cache_lock:
            _cache[cache_key] = (time.monotonic(), results)
            _cache.move_to_end(cache_key)
            while len(_cache) > MAX_CACHE_ENTRIES:
                _cache.popitem(last=False)

        return list(results)


def get_geocoding_provider() -> GeocodingProvider:
    provider = os.getenv("GEOCODER_PROVIDER", "nominatim").strip().lower()
    base_url = os.getenv("GEOCODER_BASE_URL", DEFAULT_GEOCODER_BASE_URL).strip() or DEFAULT_GEOCODER_BASE_URL
    user_agent = os.getenv("GEOCODER_USER_AGENT", DEFAULT_GEOCODER_USER_AGENT).strip() or DEFAULT_GEOCODER_USER_AGENT
    if provider == "nominatim":
        return NominatimGeocodingProvider(base_url=base_url, user_agent=user_agent)
    raise GeocodingError(f"Unsupported geocoding provider '{provider}'.", status_code=500)


async def geocode_places(query: str, *, limit: int = 5) -> list[dict[str, Any]]:
    cleaned = " ".join(query.strip().split())
    if len(cleaned) < 3:
        return []
    provider = get_geocoding_provider()
    return await provider.search(cleaned, limit=limit)
