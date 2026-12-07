"""Explainable 0–100 planning scores; none imply field or grid feasibility."""
from math import radians, sin, cos, asin, sqrt

GAP_WEIGHTS = {"charger_scarcity": 0.40, "charger_distance": 0.25, "road_access": 0.20, "activity_demand": 0.15}
SITE_WEIGHTS = {"demand_proxy": 0.30, "coverage_gap": 0.25, "road_access": 0.20, "activity_center": 0.15, "infrastructure_separation": 0.10}
ALGORITHM_VERSION = "gis-suitability-1.2"
CHARGER_PROXIMITY_KM = 10.0
PENDING_VERIFICATION = [
    "Electrical connection capacity: requires DISCOM / field verification",
    "Land ownership and site access rights",
    "Traffic safety and physical access",
    "Civil and permitting feasibility",
]


def haversine_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1, lat2, lon2 = map(radians, (a[0], a[1], b[0], b[1]))
    dlat, dlon = lat2 - lat1, lon2 - lon1
    h = sin(dlat / 2) ** 2 + cos(lat1) * cos(lat2) * sin(dlon / 2) ** 2
    return 6371.0088 * 2 * asin(min(1, sqrt(h)))


def nearby_charger_count(point: tuple[float, float], chargers: list[tuple[float, float]]) -> int:
    """Count directory records in the 10 km straight-line screening window."""
    return sum(haversine_km(point, charger) <= CHARGER_PROXIMITY_KM for charger in chargers)


def validate_weights(value: dict[str, float], expected: dict[str, float]) -> dict[str, float]:
    if set(value) != set(expected) or any(not 0 <= weight <= 1 for weight in value.values()):
        raise ValueError("Weights must use the documented factors with values between 0 and 1.")
    if abs(sum(value.values()) - 1) > 0.000001:
        raise ValueError("Weights must sum to 1.0.")
    return value


def weighted_score(factors: dict[str, float], weights: dict[str, float]) -> float:
    return round(max(0.0, min(100.0, sum(max(0, min(100, factors[key])) * weights[key] for key in weights))), 2)


def gap_score(nearby_charger_count: int, nearest_charger_km: float | None, road_access: float,
              activity: float, demand: float, weights: dict[str, float]) -> float:
    factors = {
        "charger_scarcity": 100 / (1 + nearby_charger_count),
        "charger_distance": min(100, nearest_charger_km * 10) if nearest_charger_km is not None else 0,
        "road_access": road_access,
        "activity_demand": (activity + demand) / 2,
    }
    return weighted_score(factors, weights)


def suitability_score(demand: float, gap: float, road: float, activity: float,
                      separation: float, weights: dict[str, float]) -> float:
    return weighted_score({"demand_proxy": demand, "coverage_gap": gap, "road_access": road,
                           "activity_center": activity, "infrastructure_separation": separation}, weights)


def road_access_score(distance_km: float | None) -> float:
    # Major-road proximity is a screening proxy, not proof of driveway access.
    return round(max(0.0, 100.0 - 25.0 * distance_km), 2) if distance_km is not None else 0.0


def activity_score(nearby_pois: int) -> float:
    # Saturates at five selected OSM activity POIs within 3 km.
    return float(min(100, nearby_pois * 20))
