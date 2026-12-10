import type { DataSourceItem } from './station'

export type GeocodeCandidate = {
  place_id: string
  display_name: string
  short_name: string
  latitude: number
  longitude: number
  state?: string | null
  district?: string | null
  place_type: string
}

export type TripCorridor = {
  id: string
  name: string
  origin: string
  destination: string
  origin_lat: number
  origin_lon: number
  destination_lat: number
  destination_lon: number
  states: string[]
  estimated_distance_km: number
}

export type TripPlanPayload = {
  origin_name: string
  origin_lat: number
  origin_lon: number
  destination_name: string
  destination_lat: number
  destination_lon: number
  vehicle_class: '2W' | '3W' | '4W'
  vehicle_model?: string
  battery_kwh: number
  consumption_wh_per_km: number
  vehicle_max_charge_kw?: number
  starting_soc_pct: number
  reserve_pct: number
  target_charge_pct: number
  charger_preference: 'dc_fast_only' | 'ac_allowed'
  connector_type?: string
  min_power_kw?: number
  prefer_higher_charger_count: boolean
  driving_style: 'eco' | 'normal' | 'highway_fast'
  ac_on: boolean
  extra_load: boolean
  ambient_condition: 'normal' | 'hot'
  safety_factor_pct: number
  max_detour_km: number
  comfort_spacing_enabled: boolean
  preferred_stop_spacing_km: number
  departure_time?: string
}

export type TripStation = {
  id: string
  name: string
  latitude: number
  longitude: number
  state: string
  district: string
  operator?: string | null
  charger_type: string
  standards: string[]
  canonical_connectors: string[]
  unverified_connector: boolean
  detour_fallback: boolean
  power_kw?: number | null
  total_chargers: number
  total_connectors: number
  supported_vehicle_classes: string[]
  compatibility_status: 'Compatible' | 'Unknown' | 'Not listed'
  matches_preference: boolean
  source: string
  snapshot_date: string
  status: string
  distance_along_route_km: number
  detour_km: number
}

export type TripChargingStop = TripStation & {
  stop_order: number
  arrival_soc_pct: number
  target_departure_soc_pct: number
  charge_minutes: number
  charge_energy_kwh: number
  leg_distance_km: number
  leg_energy_kwh: number
}

export type TripTimelineEvent = {
  kind: 'origin' | 'stop' | 'destination'
  label: string
  station_id?: string | null
  stop_order?: number | null
  distance_km: number
  detour_km?: number | null
  arrival_soc_pct: number
  departure_soc_pct: number
  charge_minutes: number
  charge_energy_kwh?: number | null
  leg_distance_km: number
  leg_energy_kwh: number
  power_kw?: number | null
  charger_type?: string | null
  operator?: string | null
}

export type TripSocPoint = {
  distance_km: number
  soc_pct: number
}

export type TripDeadZone = {
  id: string
  start_km: number
  end_km: number
  length_km: number
  severity: 'tight' | 'dead_zone'
  min_entry_soc_pct?: number | null
  required_soc_display: string
  recommended_charge_to_pct: number
  exceeds_battery_capacity: boolean
  advice: string
  latitude: number
  longitude: number
  geometry: [number, number][]
}

export type TripBlockingGap = {
  from_km: number
  to_km: number
  gap_km: number
  nearest_station_before: string
  nearest_station_after: string
  min_range_km_needed: number
  min_battery_kwh_needed: number
}

export type TripMatchDebug = {
  total_stations_in_db: number
  invalid_coords_skipped: number
  inside_route_bbox: number
  within_detour: number
  after_connector_filter: number
  after_min_power_filter: number
  after_status_filter: number
  auto_fallback_added: number
}

export type TripCoverageSummary = {
  coverage_within_25km_pct: number
  usable_stations_count: number
  matched_stations_count: number
  largest_gap_km: number
  dead_zone_count: number
  tight_stretch_count: number
}

export type TripRouteOption = {
  id: string
  summary: string
  provider: string
  distance_km: number
  drive_time_min: number
  charge_time_min: number
  detour_time_min: number
  total_time_min?: number | null
  geometry: [number, number][]
  feasible: boolean
  no_station_data_matched: boolean
  infeasible_reason?: string | null
  blocking_gap?: TripBlockingGap | null
  min_safe_start_soc_pct?: number | null
  safe_departure_soc_pct?: number | null
  estimated_arrival_soc_pct?: number | null
  min_enroute_soc_pct?: number | null
  effective_reserve_pct: number
  effective_consumption_wh_per_km: number
  usable_range_at_start_km: number
  full_leg_range_km: number
  journey_energy_kwh: number
  detour_energy_kwh: number
  total_energy_kwh: number
  stops: TripChargingStop[]
  timeline: TripTimelineEvent[]
  soc_profile: TripSocPoint[]
  matching_stations: TripStation[]
  usable_stations_count: number
  dead_zones: TripDeadZone[]
  coverage_summary: TripCoverageSummary
  match_debug?: TripMatchDebug | null
  avg_stop_power_kw?: number | null
  recommended: boolean
  badges: string[]
  recommendation_reason: string
  score: number
  derate_notes: string[]
  warnings: string[]
}

export type TripPlanResponse = {
  success: boolean
  data: {
    origin_name: string
    destination_name: string
    origin_lat: number
    origin_lon: number
    destination_lat: number
    destination_lon: number
    vehicle_class: '2W' | '3W' | '4W'
    vehicle_model?: string | null
    battery_kwh: number
    consumption_wh_per_km: number
    starting_soc_pct: number
    reserve_pct: number
    target_charge_pct: number
    recommended_route_id: string
    routes: TripRouteOption[]
  }
  meta: {
    routing_provider: string
    station_source: string
    snapshot_date: string
    limitations: string[]
    data_sources?: DataSourceItem[]
    assumptions_used?: string[]
    generated_at?: string
  }
}
