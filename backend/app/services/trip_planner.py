"""Pure EV trip planning, DP stop optimization, vehicle-range dead-zone classification, and route ranking."""
from __future__ import annotations

import math
from typing import Any

from app.models.trip import TripPlanRequest
from app.services.station_match import extract_route_segment, haversine_km


ABSOLUTE_MIN_RESERVE_PCT = 10.0
DETOUR_SPEED_KMH = 30.0
STOP_OVERHEAD_MIN = 4.0
# Optional comfort spacing penalty (only applied when comfort_spacing_enabled=True).
SPACING_PENALTY_PER_KM = 0.02
DEFAULT_VEHICLE_MAX_CHARGE_KW = {"4W": 60.0, "3W": 15.0, "2W": 6.0}
DEFAULT_STATION_POWER_DC_KW = 30.0
DEFAULT_STATION_POWER_AC_KW = 7.4
COVERAGE_RADIUS_KM = 25.0

_CORRIDORS: tuple[dict[str, Any], ...] = (
    {
        "id": "bengaluru-mysuru",
        "name": "Bengaluru to Mysuru",
        "origin": "Bengaluru, Karnataka",
        "destination": "Mysuru, Karnataka",
        "origin_lat": 12.9716,
        "origin_lon": 77.5946,
        "destination_lat": 12.2958,
        "destination_lon": 76.6394,
        "states": ["Karnataka"],
        "estimated_distance_km": 144.0,
    },
    {
        "id": "mumbai-belagavi",
        "name": "Mumbai to Belagavi",
        "origin": "Mumbai, Maharashtra",
        "destination": "Belagavi, Karnataka",
        "origin_lat": 19.0760,
        "origin_lon": 72.8777,
        "destination_lat": 15.8497,
        "destination_lon": 74.4977,
        "states": ["Maharashtra", "Karnataka"],
        "estimated_distance_km": 482.0,
    },
    {
        "id": "delhi-agra",
        "name": "Delhi to Agra",
        "origin": "New Delhi, Delhi",
        "destination": "Agra, Uttar Pradesh",
        "origin_lat": 28.6139,
        "origin_lon": 77.2090,
        "destination_lat": 27.1767,
        "destination_lon": 78.0081,
        "states": ["Delhi", "Uttar Pradesh"],
        "estimated_distance_km": 204.0,
    },
    {
        "id": "mumbai-pune",
        "name": "Mumbai to Pune",
        "origin": "Mumbai, Maharashtra",
        "destination": "Pune, Maharashtra",
        "origin_lat": 19.0760,
        "origin_lon": 72.8777,
        "destination_lat": 18.5204,
        "destination_lon": 73.8567,
        "states": ["Maharashtra"],
        "estimated_distance_km": 149.0,
    },
    {
        "id": "chennai-puducherry",
        "name": "Chennai to Puducherry",
        "origin": "Chennai, Tamil Nadu",
        "destination": "Puducherry",
        "origin_lat": 13.0827,
        "origin_lon": 80.2707,
        "destination_lat": 11.9416,
        "destination_lon": 79.8083,
        "states": ["Tamil Nadu", "Puducherry"],
        "estimated_distance_km": 151.0,
    },
    {
        "id": "hyderabad-vijayawada",
        "name": "Hyderabad to Vijayawada",
        "origin": "Hyderabad, Telangana",
        "destination": "Vijayawada, Andhra Pradesh",
        "origin_lat": 17.3850,
        "origin_lon": 78.4867,
        "destination_lat": 16.5062,
        "destination_lon": 80.6480,
        "states": ["Telangana", "Andhra Pradesh"],
        "estimated_distance_km": 274.0,
    },
)


def list_corridors() -> list[dict[str, Any]]:
    return [dict(row) for row in _CORRIDORS]


def find_corridor(corridor_id: str) -> dict[str, Any] | None:
    return next((dict(row) for row in _CORRIDORS if row["id"] == corridor_id), None)


def effective_consumption_wh_per_km(request: TripPlanRequest) -> tuple[float, float, list[str]]:
    """Apply safety buffer and driving-condition derating to base Wh/km."""
    style_adj = {"eco": -0.05, "normal": 0.0, "highway_fast": 0.12}[request.driving_style]
    ac_adj = 0.08 if request.ac_on else 0.0
    load_adj = 0.05 if request.extra_load else 0.0
    ambient_adj = 0.08 if request.ambient_condition == "hot" else 0.0
    safety_adj = request.safety_factor_pct / 100.0

    total_factor = max(-0.2, safety_adj + style_adj + ac_adj + load_adj + ambient_adj)
    effective_wh = request.consumption_wh_per_km * (1.0 + total_factor)
    notes = [
        f"Base consumption {request.consumption_wh_per_km:.0f} Wh/km derated by {total_factor * 100:+.0f}% "
        f"(safety {request.safety_factor_pct:.0f}%, style {request.driving_style}, "
        f"AC {'on' if request.ac_on else 'off'}, load {'extra' if request.extra_load else 'normal'}, "
        f"ambient {request.ambient_condition}) -> {effective_wh:.1f} Wh/km."
    ]
    return effective_wh, total_factor, notes


def usable_range_km(
    battery_kwh: float,
    soc_from_pct: float,
    soc_to_pct: float,
    effective_wh_per_km: float,
) -> float:
    """usable_range_km(soc_from, soc_to) = battery_kwh * (soc_from - soc_to) / 100 / (effective_wh_per_km / 1000)."""
    soc_window = soc_from_pct - soc_to_pct
    if soc_window <= 0 or effective_wh_per_km <= 0:
        return 0.0
    return battery_kwh * (soc_window / 100.0) / (effective_wh_per_km / 1000.0)


def estimate_charge_minutes(
    battery_kwh: float,
    arrival_soc_pct: float,
    target_soc_pct: float,
    station_power_kw: float | None,
    charger_type: str,
    vehicle_class: str,
    vehicle_max_charge_kw: float | None = None,
) -> tuple[float, float]:
    """Estimate charge time (minutes) and delivered kWh with 50% taper above 80% SoC."""
    if target_soc_pct <= arrival_soc_pct:
        return 0.0, 0.0
    fallback_kw = DEFAULT_STATION_POWER_DC_KW if "dc" in charger_type.casefold() else DEFAULT_STATION_POWER_AC_KW
    station_kw = float(station_power_kw) if (station_power_kw and station_power_kw > 0) else fallback_kw
    veh_cap_kw = vehicle_max_charge_kw or DEFAULT_VEHICLE_MAX_CHARGE_KW.get(vehicle_class, 50.0)
    eff_kw = max(1.5, min(station_kw, veh_cap_kw))

    low_window = max(0.0, min(80.0, target_soc_pct) - arrival_soc_pct)
    high_window = max(0.0, target_soc_pct - max(80.0, arrival_soc_pct))
    low_kwh = battery_kwh * (low_window / 100.0)
    high_kwh = battery_kwh * (high_window / 100.0)

    charge_hours = (low_kwh / eff_kw) + (high_kwh / (eff_kw * 0.5))
    return round(charge_hours * 60.0 + STOP_OVERHEAD_MIN, 1), round(low_kwh + high_kwh, 2)


def _run_dp_plan(
    *,
    route_distance_km: float,
    route_duration_min: float,
    stations: list[dict[str, Any]],
    battery_kwh: float,
    starting_soc_pct: float,
    effective_reserve_pct: float,
    target_charge_pct: float,
    effective_wh_per_km: float,
    vehicle_class: str,
    vehicle_max_charge_kw: float | None,
    comfort_spacing_enabled: bool,
    preferred_spacing_km: float,
    prefer_higher_charger_count: bool,
) -> dict[str, Any]:
    """Shortest-path DP over ALL matched usable stations minimizing trip time while staying >= reserve."""
    if starting_soc_pct < effective_reserve_pct - 1e-9:
        return {"feasible": False, "stops": [], "arrival_soc_pct": None, "total_time_min": None}

    direct_kwh = route_distance_km * effective_wh_per_km / 1000.0
    direct_arrival_soc = starting_soc_pct - (direct_kwh / battery_kwh) * 100.0
    if direct_arrival_soc >= effective_reserve_pct - 1e-9:
        return {
            "feasible": True,
            "stops": [],
            "arrival_soc_pct": round(direct_arrival_soc, 1),
            "charge_time_min": 0.0,
            "detour_time_min": 0.0,
            "detour_km": 0.0,
            "total_time_min": round(route_duration_min, 1),
            "min_enroute_soc_pct": round(direct_arrival_soc, 1),
        }

    if not stations:
        return {"feasible": False, "stops": [], "arrival_soc_pct": None, "total_time_min": None}

    n = len(stations)
    dest_idx = n + 1
    INF = float("inf")
    best: list[tuple[float, float, float, float, float, float, float, int, float, float]] = [
        (INF, INF, 0.0, 0.0, 0.0, 0.0, 100.0, -1, 0.0, 0.0) for _ in range(n + 2)
    ]
    best[0] = (0.0, route_duration_min, 0.0, 0.0, 0.0, starting_soc_pct, starting_soc_pct, -1, starting_soc_pct, 0.0)

    def node_km(idx: int) -> float:
        if idx == 0:
            return 0.0
        if idx == dest_idx:
            return route_distance_km
        return float(stations[idx - 1]["distance_along_route_km"])

    def node_detour(idx: int) -> float:
        if idx == 0 or idx == dest_idx:
            return 0.0
        return float(stations[idx - 1]["detour_km"])

    for u in range(n + 1):
        u_obj, u_time, u_chg, u_det_t, u_det_km, u_dep_soc, u_min_soc, _, _, _ = best[u]
        if math.isinf(u_obj):
            continue
        km_u = node_km(u)
        det_u = node_detour(u)
        max_leg_km = usable_range_km(battery_kwh, u_dep_soc, effective_reserve_pct, effective_wh_per_km)

        for v in range(u + 1, n + 2):
            km_v = node_km(v)
            if km_v < km_u:
                continue
            # Quick monotonic prune when along-route distance alone exceeds remaining range.
            if km_v - km_u > max_leg_km + 0.01:
                break
            det_v = node_detour(v)
            leg_km = max(0.0, km_v - km_u) + det_u + det_v
            leg_kwh = leg_km * effective_wh_per_km / 1000.0
            arr_soc = u_dep_soc - (leg_kwh / battery_kwh) * 100.0
            if arr_soc < effective_reserve_pct - 1e-9:
                continue

            min_soc_path = min(u_min_soc, arr_soc)
            spacing_pen = (
                max(0.0, leg_km - preferred_spacing_km) * SPACING_PENALTY_PER_KM
                if comfort_spacing_enabled
                else 0.0
            )
            if v == dest_idx:
                cand_obj = u_obj + spacing_pen
                if cand_obj < best[v][0]:
                    best[v] = (
                        cand_obj, u_time, u_chg, u_det_t, u_det_km, arr_soc, min_soc_path, u, arr_soc, 0.0
                    )
            else:
                st = stations[v - 1]
                # Never stop at a station where no charge is needed (arrival >= target SoC).
                if arr_soc >= target_charge_pct - 0.5:
                    continue
                dep_soc = target_charge_pct
                chg_min, chg_kwh = estimate_charge_minutes(
                    battery_kwh,
                    arr_soc,
                    dep_soc,
                    st.get("power_kw"),
                    st.get("charger_type", "AC"),
                    vehicle_class,
                    vehicle_max_charge_kw,
                )
                det_round_km = det_v * 2.0
                det_min = (det_round_km / DETOUR_SPEED_KMH) * 60.0
                charger_bonus = (
                    -0.25 * min(3, max(0, st.get("total_chargers", 1) - 1))
                    if prefer_higher_charger_count
                    else 0.0
                )
                cand_obj = u_obj + chg_min + det_min + spacing_pen + charger_bonus
                if cand_obj < best[v][0]:
                    best[v] = (
                        cand_obj,
                        u_time + chg_min + det_min,
                        u_chg + chg_min,
                        u_det_t + det_min,
                        u_det_km + det_round_km,
                        dep_soc,
                        min_soc_path,
                        u,
                        arr_soc,
                        chg_kwh,
                    )

    if math.isinf(best[dest_idx][0]):
        return {"feasible": False, "stops": [], "arrival_soc_pct": None, "total_time_min": None}

    chain: list[int] = []
    cur = best[dest_idx][7]
    while cur > 0:
        chain.append(cur)
        cur = best[cur][7]
    chain.reverse()

    stops: list[dict[str, Any]] = []
    prev_km = 0.0
    prev_det = 0.0
    for order, idx in enumerate(chain, start=1):
        st = stations[idx - 1]
        _, _, _, _, _, dep_soc, _, _, arr_soc, chg_kwh = best[idx]
        leg_km = max(0.0, st["distance_along_route_km"] - prev_km) + prev_det + st["detour_km"]
        leg_kwh = leg_km * effective_wh_per_km / 1000.0
        chg_min, _ = estimate_charge_minutes(
            battery_kwh,
            arr_soc,
            dep_soc,
            st.get("power_kw"),
            st.get("charger_type", "AC"),
            vehicle_class,
            vehicle_max_charge_kw,
        )
        stops.append({
            **st,
            "stop_order": order,
            "arrival_soc_pct": round(arr_soc, 1),
            "target_departure_soc_pct": round(dep_soc, 1),
            "charge_minutes": round(chg_min, 1),
            "charge_energy_kwh": round(chg_kwh, 2),
            "leg_distance_km": round(leg_km, 1),
            "leg_energy_kwh": round(leg_kwh, 2),
        })
        prev_km = st["distance_along_route_km"]
        prev_det = st["detour_km"]

    _, total_t, chg_t, det_t, det_km, arr_dest_soc, min_soc_seen, _, _, _ = best[dest_idx]
    return {
        "feasible": True,
        "stops": stops,
        "arrival_soc_pct": round(arr_dest_soc, 1),
        "charge_time_min": round(chg_t, 1),
        "detour_time_min": round(det_t, 1),
        "detour_km": round(det_km, 2),
        "total_time_min": round(total_t, 1),
        "min_enroute_soc_pct": round(min_soc_seen, 1),
    }


def _find_min_safe_start_soc(
    *,
    route_distance_km: float,
    route_duration_min: float,
    stations: list[dict[str, Any]],
    battery_kwh: float,
    effective_reserve_pct: float,
    target_charge_pct: float,
    effective_wh_per_km: float,
    vehicle_class: str,
    vehicle_max_charge_kw: float | None,
    comfort_spacing_enabled: bool,
    preferred_spacing_km: float,
    prefer_higher_charger_count: bool,
) -> float | None:
    top = _run_dp_plan(
        route_distance_km=route_distance_km,
        route_duration_min=route_duration_min,
        stations=stations,
        battery_kwh=battery_kwh,
        starting_soc_pct=100.0,
        effective_reserve_pct=effective_reserve_pct,
        target_charge_pct=target_charge_pct,
        effective_wh_per_km=effective_wh_per_km,
        vehicle_class=vehicle_class,
        vehicle_max_charge_kw=vehicle_max_charge_kw,
        comfort_spacing_enabled=comfort_spacing_enabled,
        preferred_spacing_km=preferred_spacing_km,
        prefer_higher_charger_count=prefer_higher_charger_count,
    )
    if not top["feasible"]:
        return None
    low = int(math.ceil(effective_reserve_pct))
    high = 100
    ans = 100
    while low <= high:
        mid = (low + high) // 2
        attempt = _run_dp_plan(
            route_distance_km=route_distance_km,
            route_duration_min=route_duration_min,
            stations=stations,
            battery_kwh=battery_kwh,
            starting_soc_pct=float(mid),
            effective_reserve_pct=effective_reserve_pct,
            target_charge_pct=target_charge_pct,
            effective_wh_per_km=effective_wh_per_km,
            vehicle_class=vehicle_class,
            vehicle_max_charge_kw=vehicle_max_charge_kw,
            comfort_spacing_enabled=comfort_spacing_enabled,
            preferred_spacing_km=preferred_spacing_km,
            prefer_higher_charger_count=prefer_higher_charger_count,
        )
        if attempt["feasible"]:
            ans = mid
            high = mid - 1
        else:
            low = mid + 1
    return float(ans)


def _find_blocking_gap(
    *,
    route_distance_km: float,
    usable_stations: list[dict[str, Any]],
    battery_kwh: float,
    starting_soc_pct: float,
    target_charge_pct: float,
    effective_reserve_pct: float,
    effective_wh_per_km: float,
) -> dict[str, Any]:
    """Identify the exact unbridgeable leg (from_km, to_km, nearest stations, min battery needed)."""
    nodes: list[tuple[float, dict[str, Any] | None]] = [(0.0, None)]
    for st in usable_stations:
        nodes.append((float(st["distance_along_route_km"]), st))
    nodes.append((route_distance_km, None))

    first_leg_range = usable_range_km(battery_kwh, starting_soc_pct, effective_reserve_pct, effective_wh_per_km)
    full_leg_range = usable_range_km(battery_kwh, target_charge_pct, effective_reserve_pct, effective_wh_per_km)

    # Walk forward greedily to find the first gap that blocks progress, or fall back to largest gap.
    worst_gap: tuple[float, float, float, dict[str, Any] | None, dict[str, Any] | None] | None = None
    for idx, ((km_a, st_a), (km_b, st_b)) in enumerate(zip(nodes, nodes[1:])):
        gap = max(0.0, km_b - km_a)
        allowed = first_leg_range if idx == 0 else full_leg_range
        if gap > allowed:
            if worst_gap is None or gap > worst_gap[2]:
                worst_gap = (km_a, km_b, gap, st_a, st_b)
    if worst_gap is None:
        # Cumulative detour made a boundary leg exceed range
        km_a, st_a = nodes[0]
        km_b, st_b = nodes[-1]
        for (a, sa), (b, sb) in zip(nodes, nodes[1:]):
            if b - a >= (km_b - km_a):
                km_a, km_b, st_a, st_b = a, b, sa, sb
        worst_gap = (km_a, km_b, max(0.0, km_b - km_a), st_a, st_b)

    from_km, to_km, gap_km, st_before, st_after = worst_gap
    usable_window_frac = max(0.05, (target_charge_pct - effective_reserve_pct) / 100.0)
    energy_needed = gap_km * (effective_wh_per_km / 1000.0)
    min_battery_kwh = round(energy_needed / usable_window_frac, 1)
    return {
        "from_km": round(from_km, 1),
        "to_km": round(to_km, 1),
        "gap_km": round(gap_km, 1),
        "nearest_station_before": (
            f"{st_before['name']} ({round(st_before['distance_along_route_km'], 1)} km)"
            if st_before
            else "Origin (0 km)"
        ),
        "nearest_station_after": (
            f"{st_after['name']} ({round(st_after['distance_along_route_km'], 1)} km)"
            if st_after
            else f"Destination ({round(route_distance_km, 1)} km)"
        ),
        "min_range_km_needed": round(gap_km, 1),
        "min_battery_kwh_needed": min_battery_kwh,
    }


def compute_dead_zones_and_coverage(
    *,
    route_distance_km: float,
    geometry: list[tuple[float, float]],
    matched_stations: list[dict[str, Any]],
    usable_stations: list[dict[str, Any]],
    battery_kwh: float,
    effective_wh_per_km: float,
    starting_soc_pct: float,
    effective_reserve_pct: float,
    target_charge_pct: float,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Classify consecutive charger gaps strictly by the vehicle's own usable range.

    - ok: gap <= 70% of leg range
    - tight (amber): 70% < gap <= 100% of leg range
    - dead_zone (red): gap > 100% of leg range
    For the first leg, uses starting_soc_pct; for subsequent legs, uses target_charge_pct.
    If zero stations matched the entire route, emits no fabricated 0..end dead zone list.
    """
    first_leg_range = usable_range_km(battery_kwh, starting_soc_pct, effective_reserve_pct, effective_wh_per_km)
    full_leg_range = usable_range_km(battery_kwh, target_charge_pct, effective_reserve_pct, effective_wh_per_km)

    # Coverage within 25 km of ANY matched charger along the route.
    intervals: list[tuple[float, float]] = []
    for st in matched_stations:
        a = max(0.0, st["distance_along_route_km"] - COVERAGE_RADIUS_KM)
        b = min(route_distance_km, st["distance_along_route_km"] + COVERAGE_RADIUS_KM)
        if b > a:
            intervals.append((a, b))
    intervals.sort()
    covered_km = 0.0
    if intervals:
        cur_a, cur_b = intervals[0]
        for a, b in intervals[1:]:
            if a <= cur_b:
                cur_b = max(cur_b, b)
            else:
                covered_km += cur_b - cur_a
                cur_a, cur_b = a, b
        covered_km += cur_b - cur_a

    coverage_pct = round(min(100.0, (covered_km / route_distance_km) * 100.0), 1) if route_distance_km > 0 else 0.0

    # If zero stations matched the entire route, do not label 0..total as a "dead zone";
    # caller surfaces "No charger data matched this route" with debug counts.
    if not usable_stations:
        return [], {
            "coverage_within_25km_pct": coverage_pct,
            "usable_stations_count": 0,
            "matched_stations_count": len(matched_stations),
            "largest_gap_km": round(route_distance_km, 1),
            "dead_zone_count": 0,
            "tight_stretch_count": 0,
        }

    points_km = [0.0] + [st["distance_along_route_km"] for st in usable_stations] + [route_distance_km]
    dead_zones: list[dict[str, Any]] = []
    largest_gap_km = 0.0
    tight_count = 0
    dz_count = 0

    for idx, (s_km, e_km) in enumerate(zip(points_km, points_km[1:])):
        gap_km = max(0.0, e_km - s_km)
        if gap_km > largest_gap_km:
            largest_gap_km = gap_km

        leg_range = first_leg_range if idx == 0 else full_leg_range
        if leg_range <= 0:
            severity = "dead_zone"
        elif gap_km <= 0.70 * leg_range:
            continue
        elif gap_km <= leg_range:
            severity = "tight"
        else:
            severity = "dead_zone"

        if severity == "tight":
            tight_count += 1
        else:
            dz_count += 1

        energy_needed_kwh = gap_km * effective_wh_per_km / 1000.0
        raw_entry_soc = (energy_needed_kwh / battery_kwh) * 100.0 + effective_reserve_pct
        ceiled_soc = float(math.ceil(raw_entry_soc / 5.0) * 5)
        exceeds_cap = ceiled_soc > 100.0
        clamped_entry_soc: float | None = None if exceeds_cap else ceiled_soc
        required_soc_display = (
            "Not reachable on one charge" if exceeds_cap else f"{int(ceiled_soc)}%"
        )
        # Never show recommended charge-to above user's max charge target.
        rec_charge_to = target_charge_pct if (exceeds_cap or ceiled_soc > target_charge_pct) else ceiled_soc

        seg_geom = extract_route_segment(geometry, s_km, e_km, total_distance_km=route_distance_km)
        mid = seg_geom[len(seg_geom) // 2] if seg_geom else geometry[0]

        if severity == "tight":
            advice = (
                f"Reachable only with a charge to {rec_charge_to:.0f}% before entry "
                f"({gap_km:.1f} km vs {leg_range:.0f} km leg range)."
            )
        elif exceeds_cap:
            advice = (
                f"Not reachable on one charge: {gap_km:.1f} km gap exceeds full-battery safe range "
                f"({usable_range_km(battery_kwh, 100.0, effective_reserve_pct, effective_wh_per_km):.0f} km)."
            )
        else:
            advice = (
                f"Exceeds your {target_charge_pct:.0f}% charge target leg range ({leg_range:.0f} km). "
                f"Requires {int(ceiled_soc)}% SoC at entry to stay above {effective_reserve_pct:.0f}% reserve."
            )

        dead_zones.append({
            "id": f"gap-{idx + 1}",
            "start_km": round(s_km, 1),
            "end_km": round(e_km, 1),
            "length_km": round(gap_km, 1),
            "severity": severity,
            "min_entry_soc_pct": clamped_entry_soc,
            "required_soc_display": required_soc_display,
            "recommended_charge_to_pct": round(rec_charge_to, 0),
            "exceeds_battery_capacity": exceeds_cap,
            "advice": advice,
            "latitude": mid[0],
            "longitude": mid[1],
            "geometry": seg_geom,
        })

    summary = {
        "coverage_within_25km_pct": coverage_pct,
        "usable_stations_count": len(usable_stations),
        "matched_stations_count": len(matched_stations),
        "largest_gap_km": round(largest_gap_km, 1),
        "dead_zone_count": dz_count,
        "tight_stretch_count": tight_count,
    }
    return dead_zones, summary


def evaluate_route(
    request: TripPlanRequest,
    route: dict[str, Any],
    matched_stations: list[dict[str, Any]],
    match_debug: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Compute complete EV charging plan, SoC profile, range-based dead zones, and timeline."""
    effective_wh, _, derate_notes = effective_consumption_wh_per_km(request)
    effective_reserve_pct = max(ABSOLUTE_MIN_RESERVE_PCT, request.reserve_pct)
    usable_stations = [st for st in matched_stations if st["matches_preference"]]
    no_station_data_matched = len(matched_stations) == 0

    dp = _run_dp_plan(
        route_distance_km=route["distance_km"],
        route_duration_min=route["duration_min"],
        stations=usable_stations,
        battery_kwh=request.battery_kwh,
        starting_soc_pct=request.starting_soc_pct,
        effective_reserve_pct=effective_reserve_pct,
        target_charge_pct=request.target_charge_pct,
        effective_wh_per_km=effective_wh,
        vehicle_class=request.vehicle_class,
        vehicle_max_charge_kw=request.vehicle_max_charge_kw,
        comfort_spacing_enabled=request.comfort_spacing_enabled,
        preferred_spacing_km=request.preferred_stop_spacing_km,
        prefer_higher_charger_count=request.prefer_higher_charger_count,
    )

    min_safe_start_soc = _find_min_safe_start_soc(
        route_distance_km=route["distance_km"],
        route_duration_min=route["duration_min"],
        stations=usable_stations,
        battery_kwh=request.battery_kwh,
        effective_reserve_pct=effective_reserve_pct,
        target_charge_pct=request.target_charge_pct,
        effective_wh_per_km=effective_wh,
        vehicle_class=request.vehicle_class,
        vehicle_max_charge_kw=request.vehicle_max_charge_kw,
        comfort_spacing_enabled=request.comfort_spacing_enabled,
        preferred_spacing_km=request.preferred_stop_spacing_km,
        prefer_higher_charger_count=request.prefer_higher_charger_count,
    )
    safe_departure_soc = (
        float(min(100, math.ceil(min_safe_start_soc / 5.0) * 5))
        if min_safe_start_soc is not None
        else None
    )

    dead_zones, coverage_summary = compute_dead_zones_and_coverage(
        route_distance_km=route["distance_km"],
        geometry=route["geometry"],
        matched_stations=matched_stations,
        usable_stations=usable_stations,
        battery_kwh=request.battery_kwh,
        effective_wh_per_km=effective_wh,
        starting_soc_pct=request.starting_soc_pct,
        effective_reserve_pct=effective_reserve_pct,
        target_charge_pct=request.target_charge_pct,
    )

    full_leg_range = usable_range_km(
        request.battery_kwh, request.target_charge_pct, effective_reserve_pct, effective_wh
    )
    start_usable_range = usable_range_km(
        request.battery_kwh, request.starting_soc_pct, effective_reserve_pct, effective_wh
    )

    warnings: list[str] = []
    if request.reserve_pct < ABSOLUTE_MIN_RESERVE_PCT:
        warnings.append(
            f"Requested {request.reserve_pct:.0f}% reserve was raised to the {ABSOLUTE_MIN_RESERVE_PCT:.0f}% absolute safety floor."
        )
    if no_station_data_matched:
        warnings.append(
            f"No charger data matched this route within {max(request.max_detour_km, 10.0):g} km."
        )
    elif not usable_stations:
        warnings.append(
            f"{len(matched_stations)} station(s) found near the route, but none matched your connector/power filters."
        )
    if any(st.get("detour_fallback") for st in usable_stations):
        warnings.append(
            f"Expanded search to 10 km detour for sparse highway stretches outside your {request.max_detour_km:g} km limit."
        )

    blocking_gap: dict[str, Any] | None = None
    infeasible_reason: str | None = None
    if not dp["feasible"]:
        blocking_gap = _find_blocking_gap(
            route_distance_km=route["distance_km"],
            usable_stations=usable_stations,
            battery_kwh=request.battery_kwh,
            starting_soc_pct=request.starting_soc_pct,
            target_charge_pct=request.target_charge_pct,
            effective_reserve_pct=effective_reserve_pct,
            effective_wh_per_km=effective_wh,
        )
        if no_station_data_matched:
            infeasible_reason = (
                f"No charger data matched this route ({route['distance_km']:.1f} km exceeds your {start_usable_range:.0f} km starting usable range)."
            )
        elif min_safe_start_soc is not None:
            infeasible_reason = (
                f"Starting SoC {request.starting_soc_pct:.0f}% cannot reach {blocking_gap['nearest_station_after']} "
                f"above {effective_reserve_pct:.0f}% reserve. Increase starting SoC to at least {min_safe_start_soc:.0f}%."
            )
        else:
            infeasible_reason = (
                f"Blocking gap from KM {blocking_gap['from_km']} to {blocking_gap['to_km']} ({blocking_gap['gap_km']} km) "
                f"exceeds your {request.target_charge_pct:.0f}% full-leg range ({full_leg_range:.0f} km). "
                f"Needs ~{blocking_gap['min_battery_kwh_needed']} kWh battery capacity or a closer charger."
            )
        warnings.append(infeasible_reason)

    timeline: list[dict[str, Any]] = [
        {
            "kind": "origin",
            "label": request.origin_name,
            "distance_km": 0.0,
            "arrival_soc_pct": round(request.starting_soc_pct, 1),
            "departure_soc_pct": round(request.starting_soc_pct, 1),
            "charge_minutes": 0.0,
            "leg_distance_km": 0.0,
            "leg_energy_kwh": 0.0,
        }
    ]
    soc_profile: list[dict[str, float]] = [{"distance_km": 0.0, "soc_pct": round(request.starting_soc_pct, 1)}]

    stops = dp["stops"]
    for stop in stops:
        soc_profile.append({"distance_km": round(stop["distance_along_route_km"], 1), "soc_pct": stop["arrival_soc_pct"]})
        soc_profile.append({"distance_km": round(stop["distance_along_route_km"], 1), "soc_pct": stop["target_departure_soc_pct"]})
        timeline.append({
            "kind": "stop",
            "label": stop["name"],
            "station_id": stop["id"],
            "stop_order": stop["stop_order"],
            "distance_km": round(stop["distance_along_route_km"], 1),
            "detour_km": stop["detour_km"],
            "arrival_soc_pct": stop["arrival_soc_pct"],
            "departure_soc_pct": stop["target_departure_soc_pct"],
            "charge_minutes": stop["charge_minutes"],
            "charge_energy_kwh": stop["charge_energy_kwh"],
            "leg_distance_km": stop["leg_distance_km"],
            "leg_energy_kwh": stop["leg_energy_kwh"],
            "power_kw": stop["power_kw"],
            "charger_type": stop["charger_type"],
            "operator": stop["operator"],
        })

    if dp["feasible"]:
        last_km = stops[-1]["distance_along_route_km"] if stops else 0.0
        last_det = stops[-1]["detour_km"] if stops else 0.0
        final_leg_km = max(0.0, route["distance_km"] - last_km) + last_det
        final_leg_kwh = final_leg_km * effective_wh / 1000.0
        timeline.append({
            "kind": "destination",
            "label": request.destination_name,
            "distance_km": round(route["distance_km"], 1),
            "arrival_soc_pct": dp["arrival_soc_pct"],
            "departure_soc_pct": dp["arrival_soc_pct"],
            "charge_minutes": 0.0,
            "leg_distance_km": round(final_leg_km, 1),
            "leg_energy_kwh": round(final_leg_kwh, 2),
        })
        soc_profile.append({"distance_km": round(route["distance_km"], 1), "soc_pct": dp["arrival_soc_pct"]})

    journey_energy_kwh = round(route["distance_km"] * effective_wh / 1000.0, 2)
    detour_energy_kwh = round((dp.get("detour_km") or 0.0) * effective_wh / 1000.0, 2)
    avg_stop_power = (
        round(sum((s.get("power_kw") or DEFAULT_STATION_POWER_AC_KW) for s in stops) / len(stops), 1)
        if stops
        else None
    )

    return {
        "id": route["id"],
        "summary": route["summary"],
        "provider": route.get("provider", "osrm"),
        "distance_km": route["distance_km"],
        "drive_time_min": route["duration_min"],
        "charge_time_min": dp.get("charge_time_min") if dp["feasible"] else 0.0,
        "detour_time_min": dp.get("detour_time_min") if dp["feasible"] else 0.0,
        "total_time_min": dp.get("total_time_min") if dp["feasible"] else None,
        "geometry": route["geometry"],
        "geojson": route.get("geojson"),
        "feasible": dp["feasible"],
        "no_station_data_matched": no_station_data_matched,
        "infeasible_reason": infeasible_reason,
        "blocking_gap": blocking_gap,
        "min_safe_start_soc_pct": min_safe_start_soc,
        "safe_departure_soc_pct": safe_departure_soc,
        "estimated_arrival_soc_pct": dp.get("arrival_soc_pct"),
        "min_enroute_soc_pct": dp.get("min_enroute_soc_pct"),
        "effective_reserve_pct": effective_reserve_pct,
        "effective_consumption_wh_per_km": round(effective_wh, 1),
        "usable_range_at_start_km": round(start_usable_range, 1),
        "full_leg_range_km": round(full_leg_range, 1),
        "journey_energy_kwh": journey_energy_kwh,
        "detour_energy_kwh": detour_energy_kwh,
        "total_energy_kwh": round(journey_energy_kwh + detour_energy_kwh, 2),
        "stops": stops,
        "timeline": timeline,
        "soc_profile": soc_profile,
        "matching_stations": matched_stations,
        "usable_stations_count": len(usable_stations),
        "dead_zones": dead_zones,
        "coverage_summary": coverage_summary,
        "match_debug": match_debug,
        "avg_stop_power_kw": avg_stop_power,
        "recommended": False,
        "badges": [],
        "recommendation_reason": "",
        "score": 0.0,
        "derate_notes": derate_notes,
        "warnings": warnings,
    }


def score_and_rank_routes(evaluated_routes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Score evaluated routes using range-based gaps and select exactly one Recommended route."""
    if not evaluated_routes:
        return []

    feasible_routes = [r for r in evaluated_routes if r["feasible"]]
    pool = feasible_routes if feasible_routes else evaluated_routes

    min_time = min((r["total_time_min"] or r["drive_time_min"]) for r in pool)
    min_stops = min(len(r["stops"]) for r in pool)
    min_gap = min(r["coverage_summary"]["largest_gap_km"] for r in pool)
    max_margin = max((r["min_enroute_soc_pct"] or 0.0) for r in pool)

    for r in evaluated_routes:
        t = r["total_time_min"] if r["total_time_min"] is not None else (r["drive_time_min"] + 999.0)
        gap = r["coverage_summary"]["largest_gap_km"]
        margin = r["min_enroute_soc_pct"] or 0.0
        dz_count = r["coverage_summary"].get("dead_zone_count", 0)
        tight_count = r["coverage_summary"].get("tight_stretch_count", 0)
        avg_chargers = (
            sum(st.get("total_chargers", 1) for st in r["stops"]) / len(r["stops"])
            if r["stops"]
            else 1.0
        )
        avg_power = r.get("avg_stop_power_kw") or 22.0
        score = (
            (1000.0 if r["feasible"] else 0.0)
            - t * 1.0
            - len(r["stops"]) * 8.0
            - gap * 0.4
            - dz_count * 40.0
            - tight_count * 6.0
            + margin * 0.5
            + min(15.0, avg_chargers * 3.0 + avg_power * 0.1)
        )
        r["score"] = round(score, 2)

        badges: list[str] = []
        if r in pool and t == min_time:
            badges.append("Fastest")
        if r in pool and len(r["stops"]) == min_stops:
            badges.append("Fewest stops")
        if r in pool and (gap == min_gap and margin >= max_margin - 2.0):
            badges.append("Safest")
        r["badges"] = badges

    best = max(evaluated_routes, key=lambda r: r["score"])
    best["recommended"] = True
    if "Recommended" not in best["badges"]:
        best["badges"] = ["Recommended", *best["badges"]]

    total_m = best["total_time_min"] or best["drive_time_min"]
    hrs, mins = divmod(int(round(total_m)), 60)
    time_str = f"{hrs}h {mins}m" if hrs else f"{mins}m"
    dz_n = best["coverage_summary"].get("dead_zone_count", 0)
    tight_n = best["coverage_summary"].get("tight_stretch_count", 0)
    if best["feasible"]:
        if dz_n == 0 and tight_n == 0:
            best["recommendation_reason"] = (
                f"Fastest feasible route ({time_str}) with {len(best['stops'])} stop(s) and comfortable charger margins."
            )
        elif dz_n == 0:
            best["recommendation_reason"] = (
                f"Best overall ({time_str}, {len(best['stops'])} stop(s)); {tight_n} tight stretch(es) requiring full charge before entry."
            )
        else:
            best["recommendation_reason"] = (
                f"Best available ({time_str}, {len(best['stops'])} stop(s)); watch {dz_n} dead zone(s)."
            )
    else:
        best["recommendation_reason"] = (
            "Infeasible with current vehicle range/starting SoC — inspect the blocking gap details below."
        )

    return sorted(evaluated_routes, key=lambda r: (not r["recommended"], not r["feasible"], -r["score"]))


def corridor_dead_zone_candidates(
    corridor: dict[str, Any],
    stations: list[dict[str, Any]],
    *,
    search_distance_km: float = 35.0,
    segment_km: float = 50.0,
) -> list[dict[str, Any]]:
    """Generate screening dead-zone candidate leads along a quick-example corridor for Budget Optimizer."""
    from app.services.station_match import project_point_to_polyline

    geometry = [
        (float(corridor["origin_lat"]), float(corridor["origin_lon"])),
        (float(corridor["destination_lat"]), float(corridor["destination_lon"])),
    ]
    total_km = haversine_km(geometry[0], geometry[1]) * 1.12
    near_progress: list[float] = []
    for st in stations:
        lat, lon = st.get("latitude"), st.get("longitude")
        if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)):
            continue
        detour, along = project_point_to_polyline(float(lat), float(lon), geometry, route_distance_km=total_km)
        if detour <= search_distance_km:
            near_progress.append(along)

    seg_count = max(1, math.ceil(total_km / segment_km))
    dead_zones: list[dict[str, Any]] = []
    corr_name = corridor.get("name") or corridor.get("id") or "Corridor"
    for idx in range(seg_count):
        s_km = idx * segment_km
        e_km = min(total_km, (idx + 1) * segment_km)
        if any(s_km <= p <= e_km for p in near_progress):
            continue
        frac = ((s_km + e_km) / 2.0) / total_km if total_km > 0 else 0.5
        mid_lat = geometry[0][0] + frac * (geometry[1][0] - geometry[0][0])
        mid_lon = geometry[0][1] + frac * (geometry[1][1] - geometry[0][1])
        dead_zones.append({
            "candidate_id": f"DZ-{corridor.get('id', 'corr')}-{int(s_km)}-{int(e_km)}",
            "site_name": f"{corr_name} Highway Site (KM {int(s_km)}-{int(e_km)})",
            "corridor_id": corridor.get("id", "corridor"),
            "corridor_name": corr_name,
            "state": corridor.get("states", ["India"])[0] if corridor.get("states") else "India",
            "district": "Highway Corridor",
            "latitude": round(mid_lat, 6),
            "longitude": round(mid_lon, 6),
            "segment_start_km": round(s_km, 1),
            "segment_end_km": round(e_km, 1),
            "estimated_cost_inr": 2500000,
            "suitability_score": 0.94,
            "origin_type": "trip_dead_zone",
            "notes": f"Highway charging gap identified along {corr_name} between KM {round(s_km, 1)} and {round(e_km, 1)}. Installing a dual-gun 60 kW DC charger bridges this corridor gap.",
        })
    return dead_zones
