"""Pydantic schemas for geocoding, road routing, EV trip planning, and range-based dead-zone guidance."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.explainability import DataSourceItem, ExplainabilityMeta
from app.services.station_match import haversine_km


class GeocodeCandidate(BaseModel):
    place_id: str
    display_name: str
    short_name: str
    latitude: float
    longitude: float
    state: str | None = None
    district: str | None = None
    place_type: str = "place"


class GeocodeResponse(BaseModel):
    success: bool = True
    data: list[GeocodeCandidate]
    meta: dict[str, Any] = Field(default_factory=dict)


class TripCorridor(BaseModel):
    id: str
    name: str
    origin: str
    destination: str
    origin_lat: float
    origin_lon: float
    destination_lat: float
    destination_lon: float
    states: list[str]
    estimated_distance_km: float = Field(gt=0)


class TripCorridorsResponse(BaseModel):
    success: bool = True
    data: list[TripCorridor]
    meta: ExplainabilityMeta | None = None


class TripPlanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    origin_name: str = Field(min_length=2, max_length=200)
    origin_lat: float = Field(ge=5.0, le=39.0)
    origin_lon: float = Field(ge=66.0, le=99.0)
    destination_name: str = Field(min_length=2, max_length=200)
    destination_lat: float = Field(ge=5.0, le=39.0)
    destination_lon: float = Field(ge=66.0, le=99.0)

    vehicle_class: Literal["2W", "3W", "4W"] = "4W"
    vehicle_model: str | None = Field(default=None, max_length=120)
    battery_kwh: float = Field(gt=0.5, le=500.0)
    consumption_wh_per_km: float = Field(gt=20.0, le=1000.0)
    vehicle_max_charge_kw: float | None = Field(default=None, gt=1.0, le=500.0)

    starting_soc_pct: float = Field(gt=0.0, le=100.0)
    reserve_pct: float = Field(ge=0.0, le=80.0, default=15.0)
    target_charge_pct: float = Field(ge=20.0, le=100.0, default=85.0)

    charger_preference: Literal["dc_fast_only", "ac_allowed"] = "ac_allowed"
    connector_type: str | None = Field(default=None, max_length=60)
    min_power_kw: float | None = Field(default=None, ge=0.0, le=500.0)
    prefer_higher_charger_count: bool = True

    driving_style: Literal["eco", "normal", "highway_fast"] = "normal"
    ac_on: bool = True
    extra_load: bool = False
    ambient_condition: Literal["normal", "hot"] = "normal"
    safety_factor_pct: float = Field(ge=0.0, le=60.0, default=15.0)

    max_detour_km: float = Field(gt=0.0, le=50.0, default=5.0)
    comfort_spacing_enabled: bool = False
    preferred_stop_spacing_km: float = Field(ge=15.0, le=300.0, default=55.0)
    departure_time: str | None = Field(default=None, max_length=40)

    @model_validator(mode="after")
    def validate_trip_constraints(self):
        if self.starting_soc_pct <= self.reserve_pct:
            raise ValueError("Starting SoC must be greater than minimum arrival reserve.")
        if self.target_charge_pct <= max(10.0, self.reserve_pct):
            raise ValueError("Max charge target % per stop must exceed the minimum reserve (at least > 10%).")
        if haversine_km((self.origin_lat, self.origin_lon), (self.destination_lat, self.destination_lon)) < 1.0:
            raise ValueError("Origin and destination must be at least 1 km apart.")
        if self.origin_name.strip().casefold() == self.destination_name.strip().casefold():
            raise ValueError("Origin and destination must be different locations.")
        return self


class TripMatchedStation(BaseModel):
    id: str
    name: str
    latitude: float
    longitude: float
    state: str
    district: str
    operator: str | None = None
    charger_type: str
    standards: list[str] = Field(default_factory=list)
    canonical_connectors: list[str] = Field(default_factory=list)
    unverified_connector: bool = False
    detour_fallback: bool = False
    power_kw: float | None = None
    total_chargers: int
    total_connectors: int
    supported_vehicle_classes: list[str] = Field(default_factory=list)
    compatibility_status: Literal["Compatible", "Unknown", "Not listed"]
    matches_preference: bool
    source: str
    snapshot_date: str
    status: str
    distance_along_route_km: float = Field(ge=0)
    detour_km: float = Field(ge=0)


class TripChargingStop(TripMatchedStation):
    stop_order: int = Field(ge=1)
    arrival_soc_pct: float = Field(ge=0, le=100)
    target_departure_soc_pct: float = Field(ge=0, le=100)
    charge_minutes: float = Field(ge=0)
    charge_energy_kwh: float = Field(ge=0)
    leg_distance_km: float = Field(ge=0)
    leg_energy_kwh: float = Field(ge=0)


class TripTimelineEvent(BaseModel):
    kind: Literal["origin", "stop", "destination"]
    label: str
    station_id: str | None = None
    stop_order: int | None = None
    distance_km: float = Field(ge=0)
    detour_km: float | None = None
    arrival_soc_pct: float = Field(ge=0, le=100)
    departure_soc_pct: float = Field(ge=0, le=100)
    charge_minutes: float = Field(ge=0)
    charge_energy_kwh: float | None = None
    leg_distance_km: float = Field(ge=0)
    leg_energy_kwh: float = Field(ge=0)
    power_kw: float | None = None
    charger_type: str | None = None
    operator: str | None = None


class TripSocPoint(BaseModel):
    distance_km: float = Field(ge=0)
    soc_pct: float = Field(ge=0, le=100)


class TripDeadZone(BaseModel):
    id: str
    start_km: float = Field(ge=0)
    end_km: float = Field(gt=0)
    length_km: float = Field(gt=0)
    severity: Literal["tight", "dead_zone"]
    min_entry_soc_pct: float | None = Field(default=None, ge=0, le=100)
    required_soc_display: str
    recommended_charge_to_pct: float = Field(ge=0, le=100)
    exceeds_battery_capacity: bool
    advice: str
    latitude: float
    longitude: float
    geometry: list[tuple[float, float]] = Field(default_factory=list)


class TripBlockingGap(BaseModel):
    from_km: float = Field(ge=0)
    to_km: float = Field(ge=0)
    gap_km: float = Field(ge=0)
    nearest_station_before: str
    nearest_station_after: str
    min_range_km_needed: float = Field(ge=0)
    min_battery_kwh_needed: float = Field(ge=0)


class TripMatchDebug(BaseModel):
    total_stations_in_db: int = Field(ge=0)
    invalid_coords_skipped: int = Field(ge=0)
    inside_route_bbox: int = Field(ge=0)
    within_detour: int = Field(ge=0)
    after_connector_filter: int = Field(ge=0)
    after_min_power_filter: int = Field(ge=0)
    after_status_filter: int = Field(ge=0)
    auto_fallback_added: int = Field(ge=0)


class TripCoverageSummary(BaseModel):
    coverage_within_25km_pct: float = Field(ge=0, le=100)
    usable_stations_count: int = Field(ge=0)
    matched_stations_count: int = Field(ge=0)
    largest_gap_km: float = Field(ge=0)
    dead_zone_count: int = Field(ge=0)
    tight_stretch_count: int = Field(ge=0)


class TripRouteOption(BaseModel):
    id: str
    summary: str
    provider: str
    distance_km: float = Field(gt=0)
    drive_time_min: float = Field(ge=0)
    charge_time_min: float = Field(ge=0)
    detour_time_min: float = Field(ge=0)
    total_time_min: float | None = Field(default=None, ge=0)
    geometry: list[tuple[float, float]]
    geojson: dict[str, Any] | None = None
    feasible: bool
    no_station_data_matched: bool = False
    infeasible_reason: str | None = None
    blocking_gap: TripBlockingGap | None = None
    min_safe_start_soc_pct: float | None = None
    safe_departure_soc_pct: float | None = None
    estimated_arrival_soc_pct: float | None = None
    min_enroute_soc_pct: float | None = None
    effective_reserve_pct: float
    effective_consumption_wh_per_km: float
    usable_range_at_start_km: float
    full_leg_range_km: float
    journey_energy_kwh: float
    detour_energy_kwh: float
    total_energy_kwh: float
    stops: list[TripChargingStop]
    timeline: list[TripTimelineEvent]
    soc_profile: list[TripSocPoint]
    matching_stations: list[TripMatchedStation]
    usable_stations_count: int
    dead_zones: list[TripDeadZone]
    coverage_summary: TripCoverageSummary
    match_debug: TripMatchDebug | None = None
    avg_stop_power_kw: float | None = None
    recommended: bool
    badges: list[str] = Field(default_factory=list)
    recommendation_reason: str
    score: float
    derate_notes: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class TripPlanData(BaseModel):
    origin_name: str
    destination_name: str
    origin_lat: float
    origin_lon: float
    destination_lat: float
    destination_lon: float
    vehicle_class: Literal["2W", "3W", "4W"]
    vehicle_model: str | None = None
    battery_kwh: float
    consumption_wh_per_km: float
    starting_soc_pct: float
    reserve_pct: float
    target_charge_pct: float
    recommended_route_id: str
    routes: list[TripRouteOption]


class TripPlanMeta(BaseModel):
    routing_provider: str
    station_source: str
    snapshot_date: str
    limitations: list[str]
    data_sources: list[DataSourceItem] = Field(default_factory=list)
    assumptions_used: list[str] = Field(default_factory=list)
    generated_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class TripPlanResponse(BaseModel):
    success: bool = True
    data: TripPlanData
    meta: TripPlanMeta
