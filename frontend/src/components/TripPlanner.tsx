import { useEffect, useMemo, useState, type FormEvent } from 'react'
import {
  AlertTriangle,
  ArrowUpDown,
  BatteryCharging,
  CheckCircle2,
  Clock,
  Info,
  MapPin,
  Navigation,
  RotateCcw,
  Route,
  ShieldAlert,
  Sparkles,
  Zap,
} from 'lucide-react'
import { loadTripCorridors, planTrip } from '../services/chargerApi'
import { CONNECTOR_OPTIONS, VEHICLE_PRESETS } from '../data/vehiclePresets'
import type {
  TripCorridor,
  TripDeadZone,
  TripPlanPayload,
  TripPlanResponse,
  TripRouteOption,
} from '../types/trip'
import PlaceAutocomplete, { type SelectedPlace } from './trip/PlaceAutocomplete'
import TripMap from './trip/TripMap'
import TripSocChart from './trip/TripSocChart'

const fmt = (value: number, digits = 1) =>
  value.toLocaleString('en-IN', { maximumFractionDigits: digits })

function formatDuration(minutes?: number | null): string {
  if (minutes == null || !Number.isFinite(minutes)) return '—'
  const total = Math.max(0, Math.round(minutes))
  const h = Math.floor(total / 60)
  const m = total % 60
  return h > 0 ? `${h}h ${m}m` : `${m}m`
}

type FormState = {
  vehicleClass: '2W' | '3W' | '4W'
  presetId: string
  vehicleModel: string
  batteryKwh: string
  consumptionWhPerKm: string
  maxChargeKw: string
  startSoc: string
  reservePct: string
  targetChargePct: string
  chargerPreference: 'dc_fast_only' | 'ac_allowed'
  connectorType: string
  minPowerKw: string
  preferHigherCount: boolean
  drivingStyle: 'eco' | 'normal' | 'highway_fast'
  acOn: boolean
  extraLoad: boolean
  ambientCondition: 'normal' | 'hot'
  safetyFactorPct: string
  maxDetourKm: string
  comfortSpacingEnabled: boolean
  preferredSpacingKm: string
  departureTime: string
}

const defaultPreset = VEHICLE_PRESETS[0]

// Permissive highway defaults so matching stations are not prematurely filtered out.
const initialFormState: FormState = {
  vehicleClass: defaultPreset.vehicleClass,
  presetId: defaultPreset.id,
  vehicleModel: defaultPreset.label,
  batteryKwh: String(defaultPreset.batteryKwh),
  consumptionWhPerKm: String(defaultPreset.consumptionWhPerKm),
  maxChargeKw: String(defaultPreset.maxChargeKw),
  startSoc: '90',
  reservePct: '15',
  targetChargePct: '85',
  chargerPreference: 'ac_allowed',
  connectorType: 'Any',
  minPowerKw: '',
  preferHigherCount: true,
  drivingStyle: 'normal',
  acOn: true,
  extraLoad: false,
  ambientCondition: 'normal',
  safetyFactorPct: '15',
  maxDetourKm: '5',
  comfortSpacingEnabled: false,
  preferredSpacingKm: '55',
  departureTime: '',
}

export default function TripPlanner() {
  const [corridors, setCorridors] = useState<TripCorridor[]>([])
  const [originPlace, setOriginPlace] = useState<SelectedPlace | null>(null)
  const [originText, setOriginText] = useState('')
  const [destPlace, setDestPlace] = useState<SelectedPlace | null>(null)
  const [destText, setDestText] = useState('')

  const [form, setForm] = useState<FormState>(initialFormState)
  const [planning, setPlanning] = useState(false)
  const [result, setResult] = useState<TripPlanResponse | null>(null)
  const [selectedRouteId, setSelectedRouteId] = useState<string>('')
  const [focusedStationId, setFocusedStationId] = useState<string | null>(null)
  const [apiError, setApiError] = useState<string>('')
  const [lastSubmittedPayload, setLastSubmittedPayload] = useState<TripPlanPayload | null>(null)
  const [submitAttempted, setSubmitAttempted] = useState(false)
  const [stationSearchFilter, setStationSearchFilter] = useState<'usable' | 'all'>('usable')

  useEffect(() => {
    const controller = new AbortController()
    loadTripCorridors(controller.signal)
      .then(setCorridors)
      .catch(() => {
        /* Quick examples are optional helpers; form works independently. */
      })
    return () => controller.abort()
  }, [])

  const validation = useMemo(() => {
    const originErr = !originPlace
      ? 'Select a starting location from search, GPS, or quick examples.'
      : undefined
    let destErr = !destPlace
      ? 'Select a destination from search or quick examples.'
      : undefined

    if (originPlace && destPlace) {
      const sameName =
        originPlace.name.trim().toLowerCase() === destPlace.name.trim().toLowerCase()
      const sameCoords =
        Math.abs(originPlace.lat - destPlace.lat) < 0.008 &&
        Math.abs(originPlace.lon - destPlace.lon) < 0.008
      if (sameName || sameCoords) {
        destErr = 'Destination must be different from starting location.'
      }
    }

    const startSoc = Number(form.startSoc)
    const reserve = Number(form.reservePct)
    const target = Number(form.targetChargePct)
    const battery = Number(form.batteryKwh)
    const consumption = Number(form.consumptionWhPerKm)

    let socErr: string | undefined
    if (!Number.isFinite(startSoc) || startSoc <= 0 || startSoc > 100) {
      socErr = 'Starting SoC must be between 1% and 100%.'
    } else if (!Number.isFinite(reserve) || reserve < 0 || reserve > 80) {
      socErr = 'Reserve must be between 0% and 80%.'
    } else if (startSoc <= reserve) {
      socErr = 'Starting SoC must be greater than minimum reserve %.'
    } else if (!Number.isFinite(target) || target <= Math.max(10, reserve) || target > 100) {
      socErr = 'Max charge target % must exceed reserve (min >10%) and be ≤ 100%.'
    }

    const vehErr =
      !Number.isFinite(battery) || battery <= 0.5 || !Number.isFinite(consumption) || consumption <= 20
        ? 'Battery capacity (>0.5 kWh) and consumption (>20 Wh/km) must be valid numbers.'
        : undefined

    const valid = !originErr && !destErr && !socErr && !vehErr
    return { originErr, destErr, socErr, vehErr, valid }
  }, [originPlace, destPlace, form])

  const filteredPresets = useMemo(
    () => VEHICLE_PRESETS.filter((p) => p.vehicleClass === form.vehicleClass),
    [form.vehicleClass]
  )

  const selectedRoute: TripRouteOption | null = useMemo(() => {
    if (!result?.data.routes.length) return null
    return (
      result.data.routes.find((r) => r.id === selectedRouteId) ||
      result.data.routes.find((r) => r.recommended) ||
      result.data.routes[0]
    )
  }, [result, selectedRouteId])

  function applyPreset(presetId: string) {
    if (presetId === 'custom') {
      setForm((prev) => ({ ...prev, presetId: 'custom', vehicleModel: '' }))
      return
    }
    const preset = VEHICLE_PRESETS.find((item) => item.id === presetId)
    if (!preset) return
    setForm((prev) => ({
      ...prev,
      presetId: preset.id,
      vehicleClass: preset.vehicleClass,
      vehicleModel: preset.label,
      batteryKwh: String(preset.batteryKwh),
      consumptionWhPerKm: String(preset.consumptionWhPerKm),
      maxChargeKw: String(preset.maxChargeKw),
    }))
  }

  function changeVehicleClass(nextClass: '2W' | '3W' | '4W') {
    const firstMatch = VEHICLE_PRESETS.find((p) => p.vehicleClass === nextClass)
    if (firstMatch) {
      applyPreset(firstMatch.id)
    } else {
      setForm((prev) => ({ ...prev, vehicleClass: nextClass, presetId: 'custom' }))
    }
  }

  function applyCorridor(corridor: TripCorridor) {
    const o: SelectedPlace = { name: corridor.origin, lat: corridor.origin_lat, lon: corridor.origin_lon }
    const d: SelectedPlace = { name: corridor.destination, lat: corridor.destination_lat, lon: corridor.destination_lon }
    setOriginPlace(o)
    setOriginText(o.name)
    setDestPlace(d)
    setDestText(d.name)
    setApiError('')
    setResult(null)
  }

  function swapLocations() {
    const prevOrigin = originPlace
    const prevOriginText = originText
    setOriginPlace(destPlace)
    setOriginText(destText)
    setDestPlace(prevOrigin)
    setDestText(prevOriginText)
    setResult(null)
    setApiError('')
  }

  function resetAll() {
    setOriginPlace(null)
    setOriginText('')
    setDestPlace(null)
    setDestText('')
    setForm(initialFormState)
    setResult(null)
    setSelectedRouteId('')
    setFocusedStationId(null)
    setApiError('')
    setSubmitAttempted(false)
  }

  async function executePlan(payload: TripPlanPayload) {
    setPlanning(true)
    setApiError('')
    setFocusedStationId(null)
    setLastSubmittedPayload(payload)
    try {
      const response = await planTrip(payload)
      setResult(response)
      setSelectedRouteId(response.data.recommended_route_id || response.data.routes[0]?.id || '')
      try {
        sessionStorage.setItem(
          'ev-infra:last-trip-plan',
          JSON.stringify({ generatedAt: new Date().toISOString(), request: payload, response })
        )
      } catch {
        /* Ignore storage errors if private mode restricts sessionStorage. */
      }
    } catch (reason) {
      setResult(null)
      setApiError(
        reason instanceof Error
          ? reason.message
          : 'Could not compute a road route. Check network or retry.'
      )
    } finally {
      setPlanning(false)
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setSubmitAttempted(true)
    if (!validation.valid || !originPlace || !destPlace) return

    const payload: TripPlanPayload = {
      origin_name: originPlace.name,
      origin_lat: originPlace.lat,
      origin_lon: originPlace.lon,
      destination_name: destPlace.name,
      destination_lat: destPlace.lat,
      destination_lon: destPlace.lon,
      vehicle_class: form.vehicleClass,
      vehicle_model: form.vehicleModel.trim() || undefined,
      battery_kwh: Number(form.batteryKwh),
      consumption_wh_per_km: Number(form.consumptionWhPerKm),
      vehicle_max_charge_kw: form.maxChargeKw ? Number(form.maxChargeKw) : undefined,
      starting_soc_pct: Number(form.startSoc),
      reserve_pct: Number(form.reservePct),
      target_charge_pct: Number(form.targetChargePct),
      charger_preference: form.chargerPreference,
      connector_type: form.connectorType === 'Any' ? undefined : form.connectorType,
      min_power_kw: form.minPowerKw ? Number(form.minPowerKw) : undefined,
      prefer_higher_charger_count: form.preferHigherCount,
      driving_style: form.drivingStyle,
      ac_on: form.acOn,
      extra_load: form.extraLoad,
      ambient_condition: form.ambientCondition,
      safety_factor_pct: Number(form.safetyFactorPct),
      max_detour_km: Number(form.maxDetourKm),
      comfort_spacing_enabled: form.comfortSpacingEnabled,
      preferred_stop_spacing_km: Number(form.preferredSpacingKm),
      departure_time: form.departureTime.trim() || undefined,
    }
    await executePlan(payload)
  }

  function sendDeadZonesToBudget(deadZones: TripDeadZone[], route: TripRouteOption) {
    if (!result) return
    const items = deadZones.map((dz) => ({
      candidate_id: `TRIP-${route.id}-${dz.id}`,
      site_name: `${result.data.origin_name.split(',')[0]}–${result.data.destination_name.split(',')[0]} Gap (KM ${dz.start_km}–${dz.end_km})`,
      state: 'India',
      district: 'Highway Corridor',
      latitude: dz.latitude,
      longitude: dz.longitude,
      estimated_cost_inr: 2500000,
      suitability_score: dz.severity === 'dead_zone' ? 0.96 : 0.85,
      origin_type: 'trip_dead_zone',
      notes: dz.advice,
    }))
    sessionStorage.setItem('pending_dead_zones', JSON.stringify(items))
    window.dispatchEvent(new CustomEvent('switch-to-budget-optimizer', { detail: { sites: items } }))
  }

  const displayedStations = useMemo(() => {
    if (!selectedRoute) return []
    return stationSearchFilter === 'usable'
      ? selectedRoute.matching_stations.filter((s) => s.matches_preference)
      : selectedRoute.matching_stations
  }, [selectedRoute, stationSearchFilter])

  return (
    <div className="trip-page">
      <div className="planning-intro">
        <h2>Road-Accurate EV Trip Planner</h2>
        <p>
          Plan safe intercity journeys across India with live road routing, charging stop optimization, alternative routes, and range-based gap analysis.
        </p>
      </div>

      <div className="trip-layout">
        <form className="trip-form" onSubmit={handleSubmit} noValidate>
          <div className="planning-form-heading">
            <h3>Route &amp; Vehicle</h3>
            <button type="button" className="planning-reset" onClick={resetAll}>
              <RotateCcw size={12} aria-hidden="true" /> Reset
            </button>
          </div>

          <div className="trip-route-inputs">
            <PlaceAutocomplete
              label="From"
              placeholder="Search origin city or address…"
              value={originPlace}
              inputText={originText}
              onInputTextChange={setOriginText}
              onSelect={(place) => {
                setOriginPlace(place)
                setResult(null)
              }}
              error={submitAttempted ? validation.originErr : undefined}
              allowCurrentLocation
            />

            <div className="trip-swap-row">
              <button
                type="button"
                className="trip-swap-btn"
                onClick={swapLocations}
                disabled={!originText && !destText}
                aria-label="Swap origin and destination"
              >
                <ArrowUpDown size={13} aria-hidden="true" /> Swap
              </button>
            </div>

            <PlaceAutocomplete
              label="To"
              placeholder="Search destination city or address…"
              value={destPlace}
              inputText={destText}
              onInputTextChange={setDestText}
              onSelect={(place) => {
                setDestPlace(place)
                setResult(null)
              }}
              error={submitAttempted || (originPlace && destPlace) ? validation.destErr : undefined}
            />
          </div>

          {corridors.length > 0 && (
            <div className="trip-quick-chips" aria-label="Quick examples">
              <span className="trip-quick-label">Quick examples:</span>
              <div className="trip-chip-list">
                {corridors.map((corr) => (
                  <button
                    key={corr.id}
                    type="button"
                    className="trip-chip"
                    onClick={() => applyCorridor(corr)}
                  >
                    {corr.name}
                  </button>
                ))}
              </div>
            </div>
          )}

          <div className="planning-field-grid">
            <label className="planning-field">
              <span>Vehicle class</span>
              <select
                value={form.vehicleClass}
                onChange={(e) => changeVehicleClass(e.target.value as '2W' | '3W' | '4W')}
              >
                <option value="4W">4W · Cars / SUVs</option>
                <option value="2W">2W · Scooters / Bikes</option>
                <option value="3W">3W · Auto / Cargo</option>
              </select>
            </label>

            <label className="planning-field">
              <span>Vehicle model</span>
              <select
                value={form.presetId}
                onChange={(e) => applyPreset(e.target.value)}
              >
                {filteredPresets.map((p) => (
                  <option key={p.id} value={p.id}>{p.label}</option>
                ))}
                <option value="custom">Custom / Manual entry</option>
              </select>
            </label>

            <label className="planning-field">
              <span>Battery capacity (kWh)</span>
              <input
                type="number"
                min="0.5"
                max="500"
                step="0.1"
                required
                value={form.batteryKwh}
                onChange={(e) => setForm((prev) => ({ ...prev, presetId: 'custom', batteryKwh: e.target.value }))}
              />
            </label>

            <label className="planning-field">
              <span>Base consumption (Wh/km)</span>
              <input
                type="number"
                min="20"
                max="1000"
                step="1"
                required
                value={form.consumptionWhPerKm}
                onChange={(e) => setForm((prev) => ({ ...prev, presetId: 'custom', consumptionWhPerKm: e.target.value }))}
              />
            </label>
          </div>

          <div className="trip-soc-grid">
            <label className="planning-field">
              <span>Current SoC (%)</span>
              <input
                type="number"
                min="1"
                max="100"
                step="1"
                required
                value={form.startSoc}
                onChange={(e) => setForm((prev) => ({ ...prev, startSoc: e.target.value }))}
              />
            </label>

            <label className="planning-field">
              <span>Min reserve (%)</span>
              <input
                type="number"
                min="0"
                max="80"
                step="1"
                required
                value={form.reservePct}
                onChange={(e) => setForm((prev) => ({ ...prev, reservePct: e.target.value }))}
              />
            </label>

            <label className="planning-field">
              <span>Charge target (%)</span>
              <input
                type="number"
                min="20"
                max="100"
                step="1"
                required
                value={form.targetChargePct}
                onChange={(e) => setForm((prev) => ({ ...prev, targetChargePct: e.target.value }))}
              />
            </label>
          </div>

          {validation.socErr && <small className="trip-field-error" role="alert">{validation.socErr}</small>}
          {validation.vehErr && <small className="trip-field-error" role="alert">{validation.vehErr}</small>}

          <details className="trip-advanced">
            <summary>Advanced charging, weather &amp; range safety options</summary>
            <div className="trip-advanced-body">
              <div className="planning-field-grid">
                <label className="planning-field">
                  <span>Charger preference</span>
                  <select
                    value={form.chargerPreference}
                    onChange={(e) =>
                      setForm((prev) => ({ ...prev, chargerPreference: e.target.value as 'dc_fast_only' | 'ac_allowed' }))
                    }
                  >
                    <option value="ac_allowed">Any charger (DC &amp; AC)</option>
                    <option value="dc_fast_only">DC fast only</option>
                  </select>
                </label>

                <label className="planning-field">
                  <span>Connector type</span>
                  <select
                    value={form.connectorType}
                    onChange={(e) => setForm((prev) => ({ ...prev, connectorType: e.target.value }))}
                  >
                    {CONNECTOR_OPTIONS.map((conn) => (
                      <option key={conn} value={conn}>{conn}</option>
                    ))}
                  </select>
                </label>

                <label className="planning-field">
                  <span>Min charger power (kW)</span>
                  <input
                    type="number"
                    min="0"
                    max="500"
                    step="1"
                    placeholder="Any"
                    value={form.minPowerKw}
                    onChange={(e) => setForm((prev) => ({ ...prev, minPowerKw: e.target.value }))}
                  />
                </label>

                <label className="planning-field">
                  <span>Max vehicle charge (kW)</span>
                  <input
                    type="number"
                    min="1"
                    max="500"
                    step="0.5"
                    value={form.maxChargeKw}
                    onChange={(e) => setForm((prev) => ({ ...prev, maxChargeKw: e.target.value }))}
                  />
                </label>

                <label className="planning-field">
                  <span>Driving style</span>
                  <select
                    value={form.drivingStyle}
                    onChange={(e) =>
                      setForm((prev) => ({ ...prev, drivingStyle: e.target.value as 'eco' | 'normal' | 'highway_fast' }))
                    }
                  >
                    <option value="eco">Eco (-5% energy)</option>
                    <option value="normal">Normal (baseline)</option>
                    <option value="highway_fast">Highway fast (+12%)</option>
                  </select>
                </label>

                <label className="planning-field">
                  <span>Ambient condition</span>
                  <select
                    value={form.ambientCondition}
                    onChange={(e) =>
                      setForm((prev) => ({ ...prev, ambientCondition: e.target.value as 'normal' | 'hot' }))
                    }
                  >
                    <option value="normal">Normal</option>
                    <option value="hot">Hot (&gt;35°C, +8%)</option>
                  </select>
                </label>

                <label className="planning-field">
                  <span>Safety buffer (%)</span>
                  <input
                    type="number"
                    min="0"
                    max="60"
                    step="1"
                    value={form.safetyFactorPct}
                    onChange={(e) => setForm((prev) => ({ ...prev, safetyFactorPct: e.target.value }))}
                  />
                </label>

                <label className="planning-field">
                  <span>Max detour (km)</span>
                  <input
                    type="number"
                    min="0.5"
                    max="50"
                    step="0.5"
                    value={form.maxDetourKm}
                    onChange={(e) => setForm((prev) => ({ ...prev, maxDetourKm: e.target.value }))}
                  />
                </label>

                {form.comfortSpacingEnabled && (
                  <label className="planning-field">
                    <span>Comfort spacing (km)</span>
                    <input
                      type="number"
                      min="15"
                      max="300"
                      step="5"
                      value={form.preferredSpacingKm}
                      onChange={(e) => setForm((prev) => ({ ...prev, preferredSpacingKm: e.target.value }))}
                    />
                  </label>
                )}

                <label className="planning-field">
                  <span>Departure time <small>(optional)</small></span>
                  <input
                    type="time"
                    value={form.departureTime}
                    onChange={(e) => setForm((prev) => ({ ...prev, departureTime: e.target.value }))}
                  />
                </label>

                <label className="planning-field">
                  <span>Custom model label</span>
                  <input
                    type="text"
                    maxLength={120}
                    placeholder="Optional vehicle name"
                    value={form.vehicleModel}
                    onChange={(e) => setForm((prev) => ({ ...prev, vehicleModel: e.target.value }))}
                  />
                </label>
              </div>

              <div className="trip-toggles">
                <label className="trip-checkbox">
                  <input
                    type="checkbox"
                    checked={form.acOn}
                    onChange={(e) => setForm((prev) => ({ ...prev, acOn: e.target.checked }))}
                  />
                  <span>AC On (+8% consumption)</span>
                </label>
                <label className="trip-checkbox">
                  <input
                    type="checkbox"
                    checked={form.extraLoad}
                    onChange={(e) => setForm((prev) => ({ ...prev, extraLoad: e.target.checked }))}
                  />
                  <span>Extra passenger/luggage load (+5%)</span>
                </label>
                <label className="trip-checkbox">
                  <input
                    type="checkbox"
                    checked={form.preferHigherCount}
                    onChange={(e) => setForm((prev) => ({ ...prev, preferHigherCount: e.target.checked }))}
                  />
                  <span>Prefer multi-charger stations</span>
                </label>
                <label className="trip-checkbox">
                  <input
                    type="checkbox"
                    checked={form.comfortSpacingEnabled}
                    onChange={(e) => setForm((prev) => ({ ...prev, comfortSpacingEnabled: e.target.checked }))}
                  />
                  <span>Comfort stop spacing (~50–60 km)</span>
                </label>
              </div>
            </div>
          </details>

          <button
            className="planning-submit"
            type="submit"
            disabled={!validation.valid || planning}
          >
            {planning ? (
              <>
                <span className="planning-spinner" /> Computing road routes…
              </>
            ) : (
              <>
                <BatteryCharging size={16} aria-hidden="true" /> Plan trip
              </>
            )}
          </button>
          <p className="trip-form-note">
            Dead zones are computed from your vehicle&apos;s battery, consumption and safety margin. Minimum 10% reserve is enforced.
          </p>
        </form>

        <section className="trip-results" aria-live="polite">
          {apiError && (
            <div className="analytics-alert trip-error" role="alert">
              <div>
                <strong>Routing error</strong>
                <p>{apiError}</p>
                <small>
                  Station directory remains available offline, but real road routing is required to compute routes (no straight-line fallback).
                </small>
              </div>
              {lastSubmittedPayload && (
                <button type="button" onClick={() => void executePlan(lastSubmittedPayload)}>
                  Retry
                </button>
              )}
            </div>
          )}

          {!result && !planning && !apiError && (
            <div className="planning-empty">
              <Route size={28} aria-hidden="true" />
              <h3>Enter origin and destination</h3>
              <p>
                Choose any two locations in India (or click a quick example) to compare real road routes, charging stops, and vehicle-range gap warnings.
              </p>
            </div>
          )}

          {planning && (
            <div className="planning-empty">
              <span className="planning-spinner" />
              <h3>Calculating road routes &amp; charging stops</h3>
              <p>Fetching road geometry, matching stations along each alternative, and running safe-range planning.</p>
            </div>
          )}

          {result && selectedRoute && (
            <>
              <div className="trip-result-head">
                <div>
                  <h3>{result.data.origin_name} → {result.data.destination_name}</h3>
                  <p>
                    {result.data.vehicle_model || result.data.vehicle_class} · {fmt(result.data.battery_kwh)} kWh · Start {fmt(result.data.starting_soc_pct, 0)}% · Effective {fmt(selectedRoute.effective_consumption_wh_per_km, 0)} Wh/km ·{' '}
                    <strong>Usable range at start: {fmt(selectedRoute.usable_range_at_start_km, 0)} km</strong> ·{' '}
                    <strong>Full-leg range ({fmt(result.data.target_charge_pct, 0)}%→{fmt(selectedRoute.effective_reserve_pct, 0)}%): {fmt(selectedRoute.full_leg_range_km, 0)} km</strong>
                  </p>
                </div>
                <span className={`trip-feasibility ${selectedRoute.feasible ? 'trip-feasible' : 'trip-infeasible'}`}>
                  {selectedRoute.feasible ? 'Safe & Feasible' : 'Infeasible'}
                </span>
              </div>

              {/* Route Comparison Cards */}
              <div className="trip-routes-compare" role="tablist" aria-label="Route alternatives">
                {result.data.routes.map((route) => {
                  const isSelected = route.id === selectedRoute.id
                  return (
                    <button
                      key={route.id}
                      type="button"
                      role="tab"
                      aria-selected={isSelected}
                      className={`trip-route-card${isSelected ? ' selected' : ''}${route.recommended ? ' recommended' : ''}`}
                      onClick={() => {
                        setSelectedRouteId(route.id)
                        setFocusedStationId(null)
                      }}
                    >
                      <div className="trip-route-card-top">
                        <strong>{route.summary || route.id}</strong>
                        <div className="trip-route-badges">
                          {route.badges.map((badge) => (
                            <span
                              key={badge}
                              className={`trip-badge ${badge === 'Recommended' ? 'trip-badge-rec' : ''}`}
                            >
                              {badge === 'Recommended' && <Sparkles size={10} aria-hidden="true" />}
                              {badge}
                            </span>
                          ))}
                        </div>
                      </div>

                      <div className="trip-route-metrics">
                        <span><b>{fmt(route.distance_km)} km</b> distance</span>
                        <span><b>{formatDuration(route.drive_time_min)}</b> drive</span>
                        <span><b>{formatDuration(route.charge_time_min)}</b> charge</span>
                        <span><b>{formatDuration(route.total_time_min)}</b> total</span>
                        <span><b>{route.stops.length}</b> stops</span>
                        <span><b>{fmt(route.coverage_summary.largest_gap_km)} km</b> max gap</span>
                      </div>

                      {route.recommended && (
                        <p className="trip-route-reason">
                          <CheckCircle2 size={12} aria-hidden="true" /> {route.recommendation_reason}
                        </p>
                      )}
                    </button>
                  )
                })}
              </div>

              {/* Zero matched stations notice */}
              {selectedRoute.no_station_data_matched && (
                <div className="trip-infeasible-banner" role="alert">
                  <ShieldAlert size={18} aria-hidden="true" />
                  <div>
                    <strong>No charger data matched this route</strong>
                    <p>
                      The station directory did not match any charger within {Math.max(Number(form.maxDetourKm), 10)} km of this road geometry.
                    </p>
                    {selectedRoute.match_debug && (
                      <small className="trip-debug-counts">
                        Pipeline counts: DB={selectedRoute.match_debug.total_stations_in_db}, bbox={selectedRoute.match_debug.inside_route_bbox}, detour={selectedRoute.match_debug.within_detour}, connector={selectedRoute.match_debug.after_connector_filter}, power={selectedRoute.match_debug.after_min_power_filter}, status={selectedRoute.match_debug.after_status_filter}, skipped_invalid={selectedRoute.match_debug.invalid_coords_skipped}.
                      </small>
                    )}
                  </div>
                </div>
              )}

              {/* Infeasible guidance banner when stations exist but a gap blocks completion */}
              {!selectedRoute.feasible && !selectedRoute.no_station_data_matched && selectedRoute.infeasible_reason && (
                <div className="trip-infeasible-banner" role="alert">
                  <ShieldAlert size={18} aria-hidden="true" />
                  <div>
                    <strong>Trip cannot be completed safely with current vehicle range / SoC</strong>
                    <p>{selectedRoute.infeasible_reason}</p>
                    {selectedRoute.blocking_gap && (
                      <small>
                        Blocking gap: KM {selectedRoute.blocking_gap.from_km}–{selectedRoute.blocking_gap.to_km} ({selectedRoute.blocking_gap.gap_km} km) between {selectedRoute.blocking_gap.nearest_station_before} and {selectedRoute.blocking_gap.nearest_station_after}. Requires ~{selectedRoute.blocking_gap.min_battery_kwh_needed} kWh battery (or {selectedRoute.blocking_gap.min_range_km_needed} km leg range).
                      </small>
                    )}
                  </div>
                </div>
              )}

              {/* Range-based Tight Stretches & Dead Zones */}
              {selectedRoute.dead_zones.length > 0 && (
                <div className="trip-deadzones-panel">
                  <div className="trip-deadzones-head">
                    <div>
                      <strong>
                        <AlertTriangle size={15} aria-hidden="true" />{' '}
                        {selectedRoute.coverage_summary.dead_zone_count} Dead zone(s) · {selectedRoute.coverage_summary.tight_stretch_count} Tight stretch(es)
                      </strong>
                      <p>Dead zones are computed from your vehicle&apos;s battery, consumption and safety margin.</p>
                    </div>
                    <button
                      type="button"
                      className="trip-budget-btn"
                      onClick={() => sendDeadZonesToBudget(selectedRoute.dead_zones, selectedRoute)}
                    >
                      Send gaps to Budget Optimizer
                    </button>
                  </div>

                  <div className="trip-deadzone-list">
                    {selectedRoute.dead_zones.map((dz) => (
                      <div key={dz.id} className={`trip-deadzone-banner ${dz.severity}`}>
                        <div className="trip-dz-meta">
                          <span className="trip-dz-sev">
                            {dz.severity === 'dead_zone'
                              ? 'Dead zone (beyond vehicle range)'
                              : 'Tight stretch (needs full charge before entry)'}
                          </span>
                          <strong>KM {fmt(dz.start_km)} – {fmt(dz.end_km)} ({fmt(dz.length_km)} km gap)</strong>
                        </div>
                        <p>{dz.advice}</p>
                        <small>
                          Required SoC at entry: <b>{dz.required_soc_display}</b>
                          {!dz.exceeds_battery_capacity && (
                            <> · Recommended charge-to: <b>{dz.recommended_charge_to_pct}%</b></>
                          )}
                        </small>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* KPI Summary & Coverage */}
              <div className="trip-summary-stats">
                <article>
                  <span>Vehicle usable / full-leg range</span>
                  <strong>{fmt(selectedRoute.usable_range_at_start_km, 0)} / {fmt(selectedRoute.full_leg_range_km, 0)} km</strong>
                  <small>{fmt(result.data.starting_soc_pct, 0)}% start vs {fmt(result.data.target_charge_pct, 0)}% stop charge</small>
                </article>
                <article>
                  <span>Total time &amp; Arrival SoC</span>
                  <strong>
                    {formatDuration(selectedRoute.total_time_min ?? selectedRoute.drive_time_min)} ·{' '}
                    {selectedRoute.estimated_arrival_soc_pct != null ? `${fmt(selectedRoute.estimated_arrival_soc_pct, 0)}%` : 'Infeasible'}
                  </strong>
                  <small>
                    {formatDuration(selectedRoute.drive_time_min)} drive + {formatDuration(selectedRoute.charge_time_min)} charge · Safe start: {selectedRoute.safe_departure_soc_pct != null ? `${selectedRoute.safe_departure_soc_pct}%` : 'Not on 1 charge'}
                  </small>
                </article>
                <article>
                  <span>Route charger coverage</span>
                  <strong>{fmt(selectedRoute.coverage_summary.coverage_within_25km_pct, 0)}% within 25 km</strong>
                  <small>
                    {selectedRoute.coverage_summary.matched_stations_count} matched ({selectedRoute.coverage_summary.usable_stations_count} usable) · largest gap {fmt(selectedRoute.coverage_summary.largest_gap_km)} km
                  </small>
                </article>
              </div>

              {/* Map */}
              <div className="trip-map-card">
                <div className="planning-section-heading">
                  <strong>Road Route, Charging Stops &amp; Gap Stretches</strong>
                  <span>Click an alternative grey route on the map to switch</span>
                </div>
                <TripMap
                  origin={{ name: result.data.origin_name, lat: result.data.origin_lat, lon: result.data.origin_lon }}
                  destination={{ name: result.data.destination_name, lat: result.data.destination_lat, lon: result.data.destination_lon }}
                  routes={result.data.routes}
                  selectedRouteId={selectedRoute.id}
                  onSelectRoute={(id) => {
                    setSelectedRouteId(id)
                    setFocusedStationId(null)
                  }}
                  focusedStationId={focusedStationId}
                  onSelectStation={setFocusedStationId}
                />
                <div className="trip-map-legend">
                  <span><i className="trip-legend-route" /> Selected route</span>
                  <span><i className="trip-legend-alt" /> Alternative route</span>
                  <span><i className="trip-legend-dz" /> Dead zone (beyond range)</span>
                  <span><i className="trip-legend-tight" /> Tight stretch</span>
                  <span><i className="trip-legend-stop" /> Charging stop</span>
                  <span><i className="trip-legend-station" /> Nearby matching station</span>
                </div>
              </div>

              {/* Stop-by-stop Timeline + SoC Chart */}
              <div className="trip-result-columns">
                <div className="trip-result-card trip-stops-card">
                  <div className="planning-section-heading">
                    <strong>Stop-by-Stop Timeline</strong>
                    <span>{selectedRoute.stops.length} charging stop(s)</span>
                  </div>
                  <div className="trip-timeline">
                    {selectedRoute.timeline.map((ev, idx) => (
                      <div key={`${ev.kind}-${idx}-${ev.label}`} className={`trip-timeline-item ${ev.kind}`}>
                        <div className="trip-tl-marker">
                          {ev.kind === 'origin' ? 'A' : ev.kind === 'destination' ? 'B' : ev.stop_order}
                        </div>
                        <div className="trip-tl-body">
                          <div className="trip-tl-head">
                            <strong>{ev.label}</strong>
                            <span>{fmt(ev.distance_km)} km</span>
                          </div>

                          <div className="trip-soc-bar-wrap" aria-label={`SoC ${ev.arrival_soc_pct}%`}>
                            <div className="trip-soc-bar">
                              <div
                                className="trip-soc-fill"
                                style={{ width: `${Math.min(100, Math.max(0, ev.departure_soc_pct))}%` }}
                              />
                            </div>
                            <small>
                              {ev.kind === 'stop'
                                ? `Arrive ${ev.arrival_soc_pct}% → Charge to ${ev.departure_soc_pct}%`
                                : `${ev.arrival_soc_pct}% SoC`}
                            </small>
                          </div>

                          {ev.kind === 'stop' && (
                            <p className="trip-tl-meta">
                              <Clock size={11} aria-hidden="true" /> {Math.round(ev.charge_minutes)} min (+{fmt(ev.charge_energy_kwh || 0)} kWh) ·{' '}
                              <Zap size={11} aria-hidden="true" /> {ev.charger_type}{ev.power_kw ? ` ${ev.power_kw} kW` : ''} ·{' '}
                              {ev.detour_km != null ? `${fmt(ev.detour_km)} km detour` : ''}
                              {ev.operator ? ` · ${ev.operator}` : ''}
                            </p>
                          )}
                          {ev.leg_distance_km > 0 && (
                            <small className="trip-tl-leg">
                              Leg: {fmt(ev.leg_distance_km)} km ({fmt(ev.leg_energy_kwh)} kWh)
                            </small>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>

                <div className="trip-result-card">
                  <div className="planning-section-heading">
                    <strong>Battery SoC vs. Route Distance</strong>
                    <span>Reserve floor {fmt(selectedRoute.effective_reserve_pct, 0)}%</span>
                  </div>
                  <TripSocChart
                    profile={selectedRoute.soc_profile}
                    distanceKm={selectedRoute.distance_km}
                    reservePct={selectedRoute.effective_reserve_pct}
                    deadZones={selectedRoute.dead_zones}
                  />
                  {selectedRoute.warnings.length > 0 && (
                    <div className="trip-warning-list">
                      {selectedRoute.warnings.map((w) => (
                        <p key={w}><Info size={12} aria-hidden="true" /> {w}</p>
                      ))}
                    </div>
                  )}
                </div>
              </div>

              {/* Synchronized Station List */}
              <details className="trip-result-details" open>
                <summary>
                  Stations along this route
                  <span>
                    {selectedRoute.usable_stations_count} matching preference · {selectedRoute.matching_stations.length} total matched
                  </span>
                </summary>
                <div className="trip-result-details-body">
                  <div className="trip-station-filter-bar">
                    <button
                      type="button"
                      className={stationSearchFilter === 'usable' ? 'active' : ''}
                      onClick={() => setStationSearchFilter('usable')}
                    >
                      Matching filters ({selectedRoute.usable_stations_count})
                    </button>
                    <button
                      type="button"
                      className={stationSearchFilter === 'all' ? 'active' : ''}
                      onClick={() => setStationSearchFilter('all')}
                    >
                      All matched ({selectedRoute.matching_stations.length})
                    </button>
                  </div>

                  {displayedStations.length === 0 ? (
                    <p className="trip-muted">No stations matched this filter.</p>
                  ) : (
                    <div className="trip-station-list">
                      {displayedStations.map((st) => {
                        const isStop = selectedRoute.stops.some((s) => s.id === st.id)
                        const isFocused = focusedStationId === st.id
                        return (
                          <button
                            key={st.id}
                            type="button"
                            className={`trip-station-row trip-station-btn${isFocused ? ' focused' : ''}${isStop ? ' is-stop' : ''}`}
                            onClick={() => setFocusedStationId(st.id)}
                          >
                            <div className="trip-station-row-head">
                              <MapPin size={13} aria-hidden="true" />
                              <strong>{st.name}</strong>
                              {isStop && <span className="trip-stop-tag">Planned Stop</span>}
                              {st.unverified_connector && <span className="trip-unverified-tag">Unverified connector</span>}
                              {st.detour_fallback && <span className="trip-fallback-tag">Extended detour</span>}
                            </div>
                            <div className="trip-station-meta">
                              <span>{fmt(st.distance_along_route_km)} km from start · {fmt(st.detour_km)} km detour</span>
                              <span>
                                {st.charger_type}{st.power_kw ? ` · ${st.power_kw} kW` : ''} · {st.standards.join(', ') || 'Standard N/A'}
                              </span>
                              <small>
                                {st.operator ? `${st.operator} · ` : ''}{st.total_chargers} charger(s) · {st.compatibility_status} · {st.status}
                              </small>
                            </div>
                          </button>
                        )
                      })}
                    </div>
                  )}
                </div>
              </details>

              {/* Assumptions, Debug Counts & Provenance */}
              <details className="trip-result-details">
                <summary>
                  Calculation assumptions &amp; matching diagnostics
                  <span>{fmt(selectedRoute.total_energy_kwh)} kWh total · {result.meta.routing_provider.toUpperCase()}</span>
                </summary>
                <div className="trip-result-details-body trip-assumptions">
                  <p>
                    Usable range formula: <code>battery_kwh × (SoC_from - SoC_to) / 100 / (Wh_per_km × (1 + safety_factor) / 1000)</code>.
                    Start usable range: <b>{fmt(selectedRoute.usable_range_at_start_km)} km</b> · Full-leg range: <b>{fmt(selectedRoute.full_leg_range_km)} km</b>.
                  </p>
                  {selectedRoute.match_debug && (
                    <p className="trip-debug-counts">
                      Match stages: DB={selectedRoute.match_debug.total_stations_in_db} → BBox={selectedRoute.match_debug.inside_route_bbox} → Detour={selectedRoute.match_debug.within_detour} (auto fallback +{selectedRoute.match_debug.auto_fallback_added}) → Connector={selectedRoute.match_debug.after_connector_filter} → Power={selectedRoute.match_debug.after_min_power_filter} → Status={selectedRoute.match_debug.after_status_filter} (invalid coords skipped={selectedRoute.match_debug.invalid_coords_skipped}).
                    </p>
                  )}
                  <ul>
                    {result.meta.assumptions_used?.map((item) => <li key={item}>{item}</li>)}
                    {result.meta.limitations.map((item) => <li key={item}>{item}</li>)}
                  </ul>
                  <p className="trip-muted">
                    <Navigation size={11} aria-hidden="true" /> Station source: {result.meta.station_source} (snapshot {result.meta.snapshot_date}).
                  </p>
                </div>
              </details>
            </>
          )}
        </section>
      </div>
    </div>
  )
}
