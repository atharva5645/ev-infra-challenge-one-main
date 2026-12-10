import { useEffect, useMemo, useState } from 'react'
import { Circle, MapContainer, Marker, Polygon, Popup, useMap, useMapEvents } from 'react-leaflet'
import L from 'leaflet'
import { CalendarDays, ChevronDown, ChevronLeft, ChevronRight, Crosshair, Database, Globe, LocateFixed, Navigation, RotateCcw, Search, SlidersHorizontal, Wifi, X } from 'lucide-react'
import { demoStations } from '../data/demoStations'
import { loadChargers, loadDistricts, loadGapZones, loadHexMetrics, loadNearbyChargers, loadStates, loadSystemStatus } from '../services/chargerApi'
import ResilientTileLayer from './ResilientTileLayer'
import AdaptiveSatelliteLayer from './AdaptiveSatelliteLayer'
import { useNavigate } from 'react-router-dom'
import type { ChargerPageMeta, ComputedGapZone, DistrictOption, HexCell, MapStation, NearbyChargerStation, StateOption, SystemStatus, VehicleClass } from '../types/station'

const indiaCenter: [number, number] = [22.7, 79.1]
const stateCenters: Record<string, [number, number]> = {
  'Andaman and Nicobar Islands': [11.7, 92.7], 'Andhra Pradesh': [15.9, 79.7], 'Arunachal Pradesh': [28.2, 94.7], Assam: [26.2, 92.9], Bihar: [25.9, 85.4], Chandigarh: [30.7, 76.8], Chhattisgarh: [21.3, 82.0],
  'Dadra and Nagar Haveli and Daman and Diu': [20.2, 72.9], Delhi: [28.6, 77.2], Goa: [15.3, 74.0], Gujarat: [22.3, 71.8], Haryana: [29.0, 76.0], 'Himachal Pradesh': [31.8, 77.2], Jharkhand: [23.6, 85.5], Karnataka: [15.0, 76.2], Kerala: [10.4, 76.3], Ladakh: [34.2, 77.6], Lakshadweep: [10.0, 72.6], 'Madhya Pradesh': [23.5, 78.5], Maharashtra: [19.3, 75.7], Manipur: [24.7, 93.9], Meghalaya: [25.5, 91.3], Mizoram: [23.2, 92.8], Nagaland: [26.1, 94.5], Odisha: [20.5, 84.4], Puducherry: [11.9, 79.8], Punjab: [31.0, 75.4], Rajasthan: [26.8, 73.8], Sikkim: [27.5, 88.5], 'Tamil Nadu': [11.1, 78.4], Telangana: [17.9, 79.0], Tripura: [23.8, 91.3], 'Uttar Pradesh': [27.0, 80.8], Uttarakhand: [30.1, 79.2], 'West Bengal': [23.0, 87.7], 'Jammu and Kashmir': [33.8, 76.5],
}

function confidenceColor(value?: number) {
  if (value === undefined) return '#8b99ad'
  if (value >= 0.8) return '#12835d'
  if (value >= 0.65) return '#d09125'
  return '#cc5b5b'
}

function stationIcon(station: MapStation, confidenceLayer: boolean) {
  const color = confidenceLayer ? confidenceColor(station.confidence) : station.isDemo ? '#bf8127' : '#079b91'
  return L.divIcon({
    className: 'station-marker-wrap',
    html: `<span class="station-marker" style="--marker-color:${color}"><span></span></span>`,
    iconSize: [22, 22],
    iconAnchor: [11, 11],
  })
}

function clusterIcon(count: number, demoOnly: boolean) {
  const color = demoOnly ? '#bf8127' : '#087f78'
  return L.divIcon({
    className: 'station-cluster-wrap',
    html: `<span class="station-cluster" style="--cluster-color:${color}">${count}</span>`,
    iconSize: [34, 34],
    iconAnchor: [17, 17],
  })
}

const userLocationIcon = L.divIcon({
  className: 'gmaps-user-marker-wrap',
  html: '<div class="gmaps-user-dot"><div class="gmaps-dot-pulse"></div><div class="gmaps-dot-core"></div></div>',
  iconSize: [32, 32],
  iconAnchor: [16, 16],
})

function MapViewController({
  state,
  district,
  stations,
  userLocation,
  nearbyActive,
  onMapReady,
}: {
  state: string
  district?: string
  stations?: MapStation[]
  userLocation?: [number, number] | null
  nearbyActive?: boolean
  onMapReady?: (map: L.Map) => void
}) {
  const map = useMap()
  useEffect(() => {
    if (onMapReady) onMapReady(map)
  }, [map, onMapReady])

  useEffect(() => {
    if (nearbyActive && userLocation) {
      map.flyTo(userLocation, 13, { duration: 0.9 })
    } else if (district && stations && stations.length > 0) {
      const lats = stations.map((s) => s.latitude)
      const lons = stations.map((s) => s.longitude)
      const minLat = Math.min(...lats)
      const maxLat = Math.max(...lats)
      const minLon = Math.min(...lons)
      const maxLon = Math.max(...lons)
      if (maxLat - minLat < 0.01 && maxLon - minLon < 0.01) {
        map.flyTo([minLat, minLon], 12, { duration: 0.8 })
      } else {
        map.fitBounds([[minLat, minLon], [maxLat, maxLon]], { padding: [40, 40], maxZoom: 13, duration: 0.8 })
      }
    } else if (district && district.toLowerCase().includes('mumbai')) {
      map.flyTo([19.076, 72.8777], 11, { duration: 0.8 })
    } else if (district && (district.toLowerCase().includes('bengaluru') || district.toLowerCase().includes('bangalore'))) {
      map.flyTo([12.9716, 77.5946], 11, { duration: 0.8 })
    } else if (state && stateCenters[state]) {
      map.flyTo(stateCenters[state], state === 'Delhi' || state === 'Chandigarh' || state === 'Puducherry' ? 8 : 6, { duration: 0.7 })
    } else {
      map.flyTo(indiaCenter, 4, { duration: 0.7 })
    }
  }, [map, state, district, stations?.length, userLocation, nearbyActive])

  useEffect(() => {
    const timer = window.setTimeout(() => map.invalidateSize(), 100)
    return () => window.clearTimeout(timer)
  }, [map])
  return null
}

function StationDetails({ station }: { station: MapStation }) {
  const classes = station.supportedVehicleClasses
  const dist = (station as any).distance_km
  return <div className="station-popup">
    {station.isDemo && <div className="popup-demo">ILLUSTRATIVE DEMO FALLBACK</div>}
    {typeof dist === 'number' && (
      <div style={{ background: '#ecfdf5', color: '#065f46', border: '1px solid #a7f3d0', padding: '3px 8px', borderRadius: 5, fontSize: '0.8rem', fontWeight: 700, marginBottom: 6, display: 'inline-flex', alignItems: 'center', gap: 4 }}>
        📍 {dist} km from your location
      </div>
    )}
    <strong>{station.name}</strong>
    <span>{station.district}, {station.state}</span>
    <dl>
      {station.operator && <div><dt>Operator</dt><dd>{station.operator}</dd></div>}
      <div><dt>Charger type</dt><dd>{station.chargerType}</dd></div>
      {station.powerKw !== undefined && <div><dt>Maximum gun power</dt><dd>{station.powerKw} kW</dd></div>}
      <div><dt>Vehicle compatibility</dt><dd>{classes?.length ? classes.join(', ') : 'Not specified by source'}</dd></div>
      {station.totalChargers !== undefined && <div><dt>Chargers / connectors</dt><dd>{station.totalChargers} / {station.totalConnectors ?? 'N/A'}</dd></div>}
      {station.address && <div className="popup-address"><dt>Address</dt><dd>{station.address}</dd></div>}
      {station.snapshotDate && <div><dt>Snapshot date</dt><dd>{station.snapshotDate}</dd></div>}
      <div><dt>Station ID</dt><dd>{station.id}</dd></div>
      <div><dt>Source</dt><dd>{station.source}</dd></div>
    </dl>
    <small>{station.isDemo ? 'Synthetic example; not a verified station listing.' : 'Directory snapshot only; this does not show real-time availability.'}</small>
  </div>
}

function stationGroups(stations: MapStation[], map: L.Map, zoom: number) {
  const buckets = new Map<string, MapStation[]>()
  for (const station of stations) {
    const point = map.project([station.latitude, station.longitude], zoom)
    const key = `${Math.floor(point.x / 48)}:${Math.floor(point.y / 48)}`
    const bucket = buckets.get(key) ?? []
    bucket.push(station)
    buckets.set(key, bucket)
  }
  return [...buckets.values()]
}

function ClusteredStationMarkers({ stations, confidenceLayer }: { stations: MapStation[]; confidenceLayer: boolean }) {
  const map = useMap()
  const [zoom, setZoom] = useState(map.getZoom())
  useMapEvents({ zoomend: () => setZoom(map.getZoom()) })
  const groups = useMemo(() => stationGroups(stations, map, zoom), [stations, map, zoom])

  return <>{groups.map((group) => {
    if (group.length === 1) {
      const station = group[0]
      return <Marker key={station.id} position={[station.latitude, station.longitude]} icon={stationIcon(station, confidenceLayer)}>
        <Popup><StationDetails station={station} /></Popup>
      </Marker>
    }
    const center: [number, number] = [group.reduce((sum, item) => sum + item.latitude, 0) / group.length, group.reduce((sum, item) => sum + item.longitude, 0) / group.length]
    const demoOnly = group.every((item) => item.isDemo)
    const bounds = L.latLngBounds(group.map((item) => [item.latitude, item.longitude] as [number, number]))
    return <Marker key={`${group[0].id}-cluster-${zoom}`} position={center} icon={clusterIcon(group.length, demoOnly)}
      eventHandlers={{ click: () => { if (zoom < 17) map.fitBounds(bounds.pad(0.3), { maxZoom: Math.min(17, zoom + 4) }) } }}>
      <Popup><div className="cluster-popup"><strong>{group.length} stations in this map cluster</strong><span>Zoom in to separate nearby locations.</span>
        <ul>{group.slice(0, 8).map((item) => <li key={item.id}>{item.operator || item.name} - {item.city || item.district}</li>)}</ul>
        {group.length > 8 && <small>and {group.length - 8} more in this cluster</small>}
      </div></Popup>
    </Marker>
  })}</>
}

export default function NationalMap() {
  const navigate = useNavigate()
  const [state, setState] = useState('')
  const [district, setDistrict] = useState('')
  const [districtOptions, setDistrictOptions] = useState<DistrictOption[]>([])
  const [vehicleClass, setVehicleClass] = useState<VehicleClass | ''>('')
  const [query, setQuery] = useState('')
  const [stationsOn, setStationsOn] = useState(true)
  const [gapsOn, setGapsOn] = useState(true)
  const [confidenceOn, setConfidenceOn] = useState(false)
  const [hexOn, setHexOn] = useState(false)
  const [hexResolution, setHexResolution] = useState<7 | 8>(7)
  const [hexCells, setHexCells] = useState<HexCell[]>([])
  const [hexLoading, setHexLoading] = useState(false)
  const [gapZones, setGapZones] = useState<ComputedGapZone[]>([])
  const [systemStatus, setSystemStatus] = useState<SystemStatus | null>(null)
  const [sourceMode, setSourceMode] = useState<'auto' | 'live' | 'offline'>('auto')
  const [basemap, setBasemap] = useState<'satellite' | 'street'>('satellite')
  const [tilesUnavailable, setTilesUnavailable] = useState(false)
  const [records, setRecords] = useState<MapStation[]>([])
  const [meta, setMeta] = useState<ChargerPageMeta | null>(null)
  const [stateOptions, setStateOptions] = useState<StateOption[]>([])
  const [mode, setMode] = useState<'loading' | 'api' | 'fallback'>('loading')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [retryVersion, setRetryVersion] = useState(0)
  const [page, setPage] = useState(1)

  // GPS Nearby Feature State
  const [userLocation, setUserLocation] = useState<[number, number] | null>(null)
  const [nearbyActive, setNearbyActive] = useState(false)
  const [locating, setLocating] = useState(false)
  const [nearbyRadius, setNearbyRadius] = useState(10)
  const [nearbyStations, setNearbyStations] = useState<NearbyChargerStation[]>([])
  const [nearbyLoading, setNearbyLoading] = useState(false)
  const [nearbyPanelOpen, setNearbyPanelOpen] = useState(true)
  const [mapInstance, setMapInstance] = useState<L.Map | null>(null)

  useEffect(() => {
    loadSystemStatus().then(setSystemStatus).catch(() => { })
  }, [retryVersion])

  useEffect(() => {
    const controller = new AbortController()
    loadStates(sourceMode, controller.signal).then(setStateOptions).catch(() => {
      if (!controller.signal.aborted) setStateOptions([])
    })
    return () => controller.abort()
  }, [retryVersion, sourceMode])

  useEffect(() => {
    if (!state) {
      setDistrictOptions([])
      setDistrict('')
      return
    }
    const controller = new AbortController()
    loadDistricts(state, sourceMode, controller.signal)
      .then((res) => {
        if (!controller.signal.aborted) setDistrictOptions(res.districts)
      })
      .catch(() => {
        if (!controller.signal.aborted) setDistrictOptions([])
      })
    return () => controller.abort()
  }, [state, sourceMode])

  useEffect(() => {
    if (!gapsOn) return
    const controller = new AbortController()
    loadGapZones({ state: state || undefined, district: district || undefined, sourceMode, signal: controller.signal })
      .then((res) => {
        if (!controller.signal.aborted) setGapZones(res.data)
      })
      .catch(() => {
        if (!controller.signal.aborted) setGapZones([])
      })
    return () => controller.abort()
  }, [gapsOn, state, district, sourceMode])

  useEffect(() => {
    if (!hexOn) return
    const controller = new AbortController()
    setHexLoading(true)
    loadHexMetrics(state || 'Karnataka', district || undefined, hexResolution, sourceMode, controller.signal)
      .then((res) => {
        if (!controller.signal.aborted) setHexCells(res.data.cells)
      })
      .catch(() => {
        if (!controller.signal.aborted) setHexCells([])
      })
      .finally(() => {
        if (!controller.signal.aborted) setHexLoading(false)
      })
    return () => controller.abort()
  }, [hexOn, state, district, hexResolution, sourceMode])

  useEffect(() => {
    const controller = new AbortController()
    setLoading(true)
    setError('')
    const requestLimit = district ? 500 : 200
    loadChargers({ state: state || undefined, district: district || undefined, page, limit: requestLimit, sourceMode, signal: controller.signal })
      .then((result) => {
        if (controller.signal.aborted) return
        setRecords(result.stations)
        setMeta(result.meta)
        setMode('api')
      })
      .catch((reason: unknown) => {
        if (controller.signal.aborted) return
        setError(reason instanceof Error ? reason.message : 'Could not load the charger directory.')
        setMeta(null)
        setRecords(demoStations)
        setMode('fallback')
      })
      .finally(() => { if (!controller.signal.aborted) setLoading(false) })
    return () => controller.abort()
  }, [state, district, page, retryVersion, sourceMode])

  useEffect(() => {
    if (!nearbyActive || !userLocation) return
    const controller = new AbortController()
    setNearbyLoading(true)
    loadNearbyChargers({
      lat: userLocation[0],
      lng: userLocation[1],
      radiusKm: nearbyRadius,
      vehicleClass: vehicleClass || undefined,
      sourceMode,
      signal: controller.signal,
    })
      .then((res) => {
        if (!controller.signal.aborted) {
          setNearbyStations(res.data)
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setNearbyStations([])
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setNearbyLoading(false)
        }
      })
    return () => controller.abort()
  }, [nearbyActive, userLocation, nearbyRadius, vehicleClass, sourceMode])

  const activeStations = nearbyActive && nearbyStations.length > 0
    ? nearbyStations
    : (mode === 'fallback' ? demoStations : records)

  const filteredStations = useMemo(() => activeStations.filter((station) => {
    const matchesState = nearbyActive || !state || station.state.trim().toLowerCase() === state.trim().toLowerCase()
    const matchesClass = !vehicleClass || station.supportedVehicleClasses?.includes(vehicleClass)
    const needle = query.trim().toLowerCase()
    const matchesSearch = !needle || `${station.name} ${station.operator || ''} ${station.district} ${station.state} ${station.id}`.toLowerCase().includes(needle)
    return matchesState && matchesClass && matchesSearch
  }), [activeStations, state, vehicleClass, query, nearbyActive])

  const knownConfidence = filteredStations.filter((station) => station.confidence !== undefined).length
  const hasHighConfidence = filteredStations.some((station) => station.confidence !== undefined && station.confidence >= 0.8)
  const hasMediumConfidence = filteredStations.some((station) => station.confidence !== undefined && station.confidence >= 0.65 && station.confidence < 0.8)
  const hasLowConfidence = filteredStations.some((station) => station.confidence !== undefined && station.confidence < 0.65)
  const hasMissingConfidence = filteredStations.some((station) => station.confidence === undefined)
  const states = stateOptions.length ? stateOptions : [...new Set(activeStations.map((station) => station.state))].sort().map((name) => ({ name, code: name, stations: 0 }))

  function resetFilters() {
    setState('')
    setDistrict('')
    setVehicleClass('')
    setQuery('')
    setPage(1)
    setNearbyActive(false)
    setUserLocation(null)
    setNearbyStations([])
  }

  function toggleUserLocation() {
    if (nearbyActive && userLocation) {
      if (mapInstance) {
        mapInstance.flyTo(userLocation, 13, { duration: 0.8 })
      }
      setNearbyPanelOpen(true)
      return
    }

    if (!navigator.geolocation) {
      alert('Geolocation is not supported by your browser.')
      return
    }

    setLocating(true)
    navigator.geolocation.getCurrentPosition(
      (position) => {
        setLocating(false)
        const lat = position.coords.latitude
        const lng = position.coords.longitude
        setUserLocation([lat, lng])
        setNearbyActive(true)
        setNearbyPanelOpen(true)
        setState('')
        setDistrict('')
        if (mapInstance) {
          mapInstance.flyTo([lat, lng], 13, { duration: 1.0 })
        }
      },
      (err) => {
        setLocating(false)
        let msg = 'Could not access your location.'
        if (err.code === 1) msg = 'Location permission was denied. Please allow location access in your browser settings to find nearby chargers.'
        else if (err.code === 2) msg = 'Position unavailable. Please check your network or GPS connection.'
        else if (err.code === 3) msg = 'Location request timed out. Please try again.'
        alert(msg)
      },
      { enableHighAccuracy: true, timeout: 10000, maximumAge: 60000 }
    )
  }

  function turnOffNearby() {
    setNearbyActive(false)
    setUserLocation(null)
    setNearbyStations([])
  }

  function focusStation(station: NearbyChargerStation) {
    if (mapInstance) {
      mapInstance.flyTo([station.latitude, station.longitude], 15, { duration: 0.8 })
    }
  }

  function chooseState(value: string) {
    if (nearbyActive) turnOffNearby()
    setState(value)
    setDistrict('')
    setPage(1)
  }

  function retryApi() {
    setRetryVersion((value) => value + 1)
  }

  const pageCount = mode === 'api' ? (meta?.totalPages ?? 0) : 1
  const pageLoadingLabel = mode === 'loading' ? 'Loading the BEE station directory...' : ''
  const showEmpty = !loading && filteredStations.length === 0
  const selectedSource = sourceMode === 'auto' ? (meta?.served_from === 'local_snapshot' ? 'offline' : 'live') : sourceMode

  return <div className="map-dashboard">
    <div className="national-map-heading">
      <div><span className="national-map-kicker">PUBLIC STATION DIRECTORY</span><h2>Charging infrastructure across India</h2><p>Explore mapped station records and coverage indicators by state or district.</p></div>
      <div className="source-toggle-group" role="group" aria-label="Directory source">
        <span className="source-toggle-label">Data source</span>
        <div className="source-toggle-options">
          <button type="button" className={selectedSource === 'live' ? 'active' : ''} aria-pressed={selectedSource === 'live'} onClick={() => { setSourceMode('live'); setPage(1) }} title="Query the live directory API">
            <Wifi size={16} aria-hidden="true" /><span><strong>Online directory</strong><small>{systemStatus?.live_dataset_total ? `${systemStatus.live_dataset_total.toLocaleString('en-IN')} records` : 'Current source'}</small></span>
          </button>
          <button type="button" className={selectedSource === 'offline' ? 'active' : ''} aria-pressed={selectedSource === 'offline'} onClick={() => { setSourceMode('offline'); setPage(1) }} title="Use the locally stored directory snapshot">
            <Database size={16} aria-hidden="true" /><span><strong>Local snapshot</strong><small>{systemStatus?.offline_snapshot_total ? `${systemStatus.offline_snapshot_total.toLocaleString('en-IN')} records` : 'Stored source'}</small></span>
          </button>
        </div>
      </div>
    </div>
    <div className="map-stats" aria-label="Directory summary">
      <div className="map-stat"><Globe size={19} aria-hidden="true" /><div><span>Stations shown</span><strong>{filteredStations.length.toLocaleString('en-IN')}</strong></div></div>
      <div className="map-stat"><Database size={19} aria-hidden="true" /><div><span>{mode === 'fallback' ? 'Illustrative examples' : 'Matching directory records'}</span><strong>{mode === 'api' ? meta?.totalAvailable.toLocaleString('en-IN') ?? '—' : mode === 'fallback' ? demoStations.length.toLocaleString('en-IN') : '—'}</strong></div></div>
      <div className="map-stat"><CalendarDays size={19} aria-hidden="true" /><div><span>Directory snapshot</span><strong>{mode === 'api' ? meta?.snapshotLabel ?? '—' : mode === 'fallback' ? 'Demo data' : 'Loading'}</strong></div></div>
    </div>

    <div className="map-toolbar">
      <label className="map-search"><span>Search this page</span><div><Search size={16} aria-hidden="true" /><input aria-label="Search loaded stations" placeholder="Station, operator or place" value={query} onChange={(event) => setQuery(event.target.value)} /></div></label>
      <label className="map-select"><span>State</span><select value={state} onChange={(event) => chooseState(event.target.value)}><option value="">All India</option>{states.map((item) => <option value={item.name} key={item.code}>{item.name}</option>)}</select></label>
      <label className="map-select"><span>District</span><select value={district} disabled={!state} onChange={(event) => { setDistrict(event.target.value); setPage(1) }}><option value="">All districts</option>{districtOptions.map((item) => <option value={item.name} key={item.name}>{item.name} ({item.station_count.toLocaleString('en-IN')})</option>)}</select></label>
      <label className="map-select"><span>Vehicle</span><select value={vehicleClass} onChange={(event) => setVehicleClass(event.target.value as VehicleClass | '')}><option value="">All classes</option><option value="2W">2W</option><option value="3W">3W</option><option value="4W">4W</option></select></label>
      <div className="map-toolbar-actions">{state && <button type="button" className="reset-map-filters map-create-project" onClick={() => navigate(`/workspace?new=1&state=${encodeURIComponent(state)}&district=${encodeURIComponent(district)}`)}>Create planning project</button>}
      <button type="button" className="reset-map-filters" onClick={resetFilters} title="Reset search and filters"><RotateCcw size={14} /><span>Clear</span></button>
      {mode === 'api' && pageCount > 1 && <div className="map-pagination" aria-label="Station directory pages">
        <button disabled={loading || page <= 1} onClick={() => setPage((value) => Math.max(1, value - 1))} aria-label="Previous page"><ChevronLeft size={14} /></button>
        <span>Page {meta?.page ?? page} of {pageCount}</span>
        <button disabled={loading || page >= pageCount} onClick={() => setPage((value) => Math.min(pageCount, value + 1))} aria-label="Next page"><ChevronRight size={14} /></button>
      </div>}</div>
    </div>

    {mode === 'fallback' && <div className="api-fallback-banner" role="status"><span><strong>API unavailable.</strong> Showing {demoStations.length} illustrative demo stations instead of official directory records. {error}</span><button onClick={retryApi}>Retry API</button></div>}

    <div className="map-frame">
      <MapContainer center={indiaCenter} zoom={4} minZoom={3} maxZoom={18} maxBounds={[[4, 65], [38, 100]]} maxBoundsViscosity={0.7} scrollWheelZoom className="india-map">
        <MapViewController
          state={state}
          district={district}
          stations={filteredStations}
          userLocation={userLocation}
          nearbyActive={nearbyActive}
          onMapReady={setMapInstance}
        />
        <ResilientTileLayer onTilesStatusChange={basemap === 'street' ? setTilesUnavailable : undefined} />
        {basemap === 'satellite' && <AdaptiveSatelliteLayer onTilesStatusChange={setTilesUnavailable} />}
        {nearbyActive && userLocation && (
          <>
            <Marker position={userLocation} icon={userLocationIcon} zIndexOffset={1000}>
              <Popup>
                <div className="user-location-popup">
                  <strong>📍 Your Location</strong>
                  <span>Scanning {nearbyRadius} km radius for EV chargers</span>
                  <small>{userLocation[0].toFixed(5)}, {userLocation[1].toFixed(5)}</small>
                </div>
              </Popup>
            </Marker>
            <Circle
              center={userLocation}
              radius={nearbyRadius * 1000}
              pathOptions={{
                color: '#1a73e8',
                fillColor: '#1a73e8',
                fillOpacity: 0.08,
                weight: 1.5,
                dashArray: '5 5',
              }}
            />
          </>
        )}
        {gapsOn && gapZones.map((zone) => {
          const zoneColor = zone.color || (zone.severity.toLowerCase().includes('critical') || zone.severity.toLowerCase().includes('severe') ? '#dc2626' : '#d97706')
          return (
            <Circle
              key={zone.id}
              center={zone.center}
              radius={zone.radius}
              pathOptions={{
                color: zoneColor,
                fillColor: zoneColor,
                fillOpacity: 0.18,
                weight: 2,
                dashArray: zone.type === 'corridor_dead_zone' ? '6 6' : '3 3'
              }}
            >
              <Popup>
                <div className="gap-popup">
                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 6 }}>
                    <strong>{zone.name}</strong>
                    <span style={{
                      fontSize: '0.72rem',
                      padding: '2px 6px',
                      borderRadius: 4,
                      background: zoneColor,
                      color: '#fff',
                      fontWeight: 600,
                      textTransform: 'uppercase'
                    }}>{zone.severity}</span>
                  </div>
                  <div style={{ fontSize: '0.82rem', color: '#475569', marginBottom: 4 }}>
                    📍 {zone.district}, {zone.state}
                  </div>
                  <p style={{ margin: '6px 0', fontSize: '0.82rem', lineHeight: 1.4 }}>{zone.note}</p>
                  <div style={{ fontSize: '0.8rem', marginBottom: 2 }}>
                    <strong>Nearest Existing Station:</strong> {zone.gap_distance_km} km
                  </div>
                  <div style={{ fontSize: '0.8rem', marginBottom: 4 }}>
                    <strong>Radius of Concern:</strong> {(zone.radius / 1000).toFixed(0)} km
                  </div>
                  {zone.recommendation && (
                    <div style={{ marginTop: 6, padding: '4px 8px', background: '#f1f5f9', borderRadius: 4, fontSize: '0.78rem', color: '#0f172a' }}>
                      💡 <strong>Recommended:</strong> {zone.recommendation}
                    </div>
                  )}
                  <small style={{ display: 'block', marginTop: 4, color: '#94a3b8', fontSize: '0.7rem' }}>
                    Type: {zone.type.replace(/_/g, ' ')}
                  </small>
                </div>
              </Popup>
            </Circle>
          )
        })}
        {hexOn && hexCells.map((cell) => {
          const fillColor = cell.priority === 'High Gap' ? '#dc2626' : cell.priority === 'Medium Gap' ? '#d97706' : '#059669'
          return (
            <Polygon
              key={cell.cell_id}
              positions={cell.boundary}
              pathOptions={{ color: fillColor, fillColor, fillOpacity: 0.35, weight: 1.5 }}
            >
              <Popup>
                <div className="gap-popup">
                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 6 }}>
                    <strong>⬡ H3 Hex (Res {cell.resolution})</strong>
                    <span style={{ fontSize: '0.75rem', padding: '2px 6px', borderRadius: 4, background: fillColor, color: '#fff', fontWeight: 600 }}>{cell.priority}</span>
                  </div>
                  <div style={{ fontSize: '0.85rem', marginBottom: 2 }}><strong>Gap Score:</strong> {(cell.gap_score * 100).toFixed(1)} / 100</div>
                  <div style={{ fontSize: '0.85rem', marginBottom: 2 }}><strong>Stations:</strong> {cell.charger_count} ({cell.fast_charger_count} DC fast)</div>
                  <div style={{ fontSize: '0.85rem', marginBottom: 2 }}><strong>Nearest Station:</strong> {cell.distance_to_nearest_charger_km} km</div>
                  <div style={{ fontSize: '0.85rem', marginBottom: 4 }}><strong>Allocated synthetic registrations (demo):</strong> {cell.ev_demand_proxy.toLocaleString('en-IN')}</div>
                  <small style={{ color: '#64748b', fontSize: '0.7rem' }}>Cell: {cell.cell_id}</small>
                </div>
              </Popup>
            </Polygon>
          )
        })}
        {stationsOn && <ClusteredStationMarkers stations={filteredStations} confidenceLayer={confidenceOn} />}
      </MapContainer>

      <div className="map-basemap-switch" role="group" aria-label="Map background">
        <button type="button" className={basemap === 'satellite' ? 'active' : ''} aria-pressed={basemap === 'satellite'} onClick={() => { setBasemap('satellite'); setTilesUnavailable(false) }}>Satellite</button>
        <button type="button" className={basemap === 'street' ? 'active' : ''} aria-pressed={basemap === 'street'} onClick={() => { setBasemap('street'); setTilesUnavailable(false) }}>Street</button>
      </div>

      <details className="map-layer-card">
        <summary className="layer-heading"><SlidersHorizontal size={16} /><strong>Map layers</strong><ChevronDown size={15} aria-hidden="true" /></summary>
        <label><input type="checkbox" checked={stationsOn} onChange={(event) => setStationsOn(event.target.checked)} /><span className="layer-dot station-dot" />Charging stations ({filteredStations.length})</label>
        <label><input type="checkbox" checked={gapsOn} onChange={(event) => setGapsOn(event.target.checked)} /><span className="layer-dot gap-dot" />Computed Gap Zones ({gapZones.length})</label>
        <label><input type="checkbox" checked={hexOn} onChange={(event) => setHexOn(event.target.checked)} /><span className="layer-dot" style={{ background: '#8b5cf6' }} />H3 Hex Spatial Layer (Res {hexResolution})</label>
        {hexOn && (
          <div style={{ marginLeft: 22, marginTop: 4, marginBottom: 8, display: 'flex', gap: 6, alignItems: 'center' }}>
            <span style={{ fontSize: '0.75rem', color: '#64748b' }}>Resolution:</span>
            <button
              type="button"
              onClick={() => setHexResolution(7)}
              style={{
                fontSize: '0.7rem',
                padding: '2px 6px',
                borderRadius: 4,
                border: hexResolution === 7 ? '1px solid #8b5cf6' : '1px solid #cbd5e1',
                background: hexResolution === 7 ? '#f5f3ff' : '#fff',
                color: hexResolution === 7 ? '#6d28d9' : '#475569',
                cursor: 'pointer',
                fontWeight: hexResolution === 7 ? 600 : 400
              }}
            >
              Res 7 (~5 km²)
            </button>
            <button
              type="button"
              onClick={() => setHexResolution(8)}
              style={{
                fontSize: '0.7rem',
                padding: '2px 6px',
                borderRadius: 4,
                border: hexResolution === 8 ? '1px solid #8b5cf6' : '1px solid #cbd5e1',
                background: hexResolution === 8 ? '#f5f3ff' : '#fff',
                color: hexResolution === 8 ? '#6d28d9' : '#475569',
                cursor: 'pointer',
                fontWeight: hexResolution === 8 ? 600 : 400
              }}
            >
              Res 8 (~0.7 km²)
            </button>
          </div>
        )}
        {hexOn && (
          <div className="confidence-legend">
            <span><i style={{ background: '#dc2626' }} />High Gap</span>
            <span><i style={{ background: '#d97706' }} />Medium</span>
            <span><i style={{ background: '#059669' }} />Adequate</span>
            {hexLoading && <small style={{ color: '#6366f1' }}>Computing H3 cells…</small>}
          </div>
        )}
        <label><input type="checkbox" checked={confidenceOn} onChange={(event) => setConfidenceOn(event.target.checked)} /><span className="layer-dot confidence-dot" />Charger confidence</label>
        {confidenceOn && (knownConfidence > 0 ? <div className="confidence-legend">
          {hasHighConfidence && <span><i className="high" />High</span>}
          {hasMediumConfidence && <span><i className="medium" />Medium</span>}
          {hasLowConfidence && <span><i className="low" />Low</span>}
          {hasMissingConfidence && <span><i className="unknown" />No data</span>}
          <small>Illustrative demo scores only</small>
        </div> : <div className="confidence-unavailable">No confidence scores are provided in the BEE snapshot.</div>)}
      </details>

      <button
        type="button"
        className={`gmaps-location-fab ${nearbyActive ? 'active' : ''} ${locating ? 'locating' : ''}`}
        onClick={toggleUserLocation}
        title={nearbyActive ? 'Center on your location (Click to refresh)' : 'Find EV chargers near my location (GPS)'}
        aria-label="Find EV chargers near my current location"
      >
        <Crosshair size={22} className={locating ? 'spin' : ''} />
        {nearbyActive && <span className="gmaps-active-indicator" />}
      </button>

      {nearbyActive && userLocation && nearbyPanelOpen && (
        <div className="nearby-chargers-panel" role="region" aria-label="Nearby EV chargers">
          <div className="nearby-panel-header">
            <div className="nearby-title-wrap">
              <Navigation size={18} className="nearby-icon" />
              <div>
                <strong>Chargers Near You</strong>
                <span>{nearbyStations.length} stations within {nearbyRadius} km</span>
              </div>
            </div>
            <button
              type="button"
              className="nearby-close-btn"
              onClick={() => setNearbyPanelOpen(false)}
              title="Minimize nearby list"
              aria-label="Close"
            >
              <X size={15} />
            </button>
          </div>

          <div className="nearby-radius-pills">
            <span className="radius-label">Radius:</span>
            {[3, 5, 10, 15, 25].map((r) => (
              <button
                key={r}
                type="button"
                className={`radius-pill ${nearbyRadius === r ? 'active' : ''}`}
                onClick={() => setNearbyRadius(r)}
              >
                {r} km
              </button>
            ))}
          </div>

          {nearbyLoading ? (
            <div className="nearby-loading">Searching public EV chargers near your coordinates...</div>
          ) : nearbyStations.length === 0 ? (
            <div className="nearby-empty">
              No chargers found within {nearbyRadius} km of your position. Try selecting 15 km or 25 km above.
            </div>
          ) : (
            <div className="nearby-list">
              {nearbyStations.map((station) => (
                <div
                  key={station.id}
                  className="nearby-station-card"
                  onClick={() => focusStation(station)}
                  title="Click to view on map"
                >
                  <div className="nearby-station-top">
                    <strong className="nearby-station-name">{station.name}</strong>
                    <span className="nearby-dist-badge">📍 {station.distance_km} km</span>
                  </div>
                  <div className="nearby-station-sub">
                    {station.operator || station.district} • {station.chargerType}
                  </div>
                  <div className="nearby-station-tags">
                    {station.powerKw !== undefined && (
                      <span className="nearby-tag power">{station.powerKw} kW</span>
                    )}
                    <span className="nearby-tag">{station.totalChargers ?? 1} guns</span>
                    {station.supportedVehicleClasses?.map((c) => (
                      <span key={c} className="nearby-tag class">{c}</span>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {nearbyActive && userLocation && !nearbyPanelOpen && (
        <button
          type="button"
          className="nearby-reopen-pill"
          onClick={() => setNearbyPanelOpen(true)}
          style={{
            position: 'absolute',
            zIndex: 500,
            left: 14,
            bottom: 40,
            background: '#ffffff',
            border: '1px solid #1a73e8',
            borderRadius: 20,
            padding: '5px 12px',
            boxShadow: '0 2px 8px rgba(0,0,0,0.18)',
            color: '#1a73e8',
            fontSize: '0.78rem',
            fontWeight: 600,
            cursor: 'pointer',
            display: 'inline-flex',
            alignItems: 'center',
            gap: 6
          }}
        >
          <Navigation size={13} />
          {nearbyStations.length} chargers near you ({nearbyRadius} km)
        </button>
      )}

      <button className="india-reset" onClick={() => resetFilters()} title="Return to India view"><LocateFixed size={15} /><span>India</span></button>
      {(stationsOn || gapsOn) && <div className="map-legend">
        {stationsOn && <span><i className={`legend-station ${mode === 'fallback' ? 'legend-demo' : ''}`} />{mode === 'fallback' ? 'Demo station' : 'BEE station'}</span>}
        {gapsOn && <span><i className="legend-gap" />Computed deficit zone</span>}
      </div>}
      {tilesUnavailable && <div className="tile-warning" role="status">{basemap === 'satellite' ? 'Satellite imagery is unavailable for some tiles. Street detail is shown underneath.' : 'Map tiles are unreachable. Station markers and overlays remain available.'}</div>}
      {(loading || pageLoadingLabel) && <div className="map-loading" role="status">{pageLoadingLabel}</div>}
      {showEmpty && <div className="map-empty" role="status">No stations match these filters on the loaded page.</div>}
    </div>

    <div className="map-data-footer">
      <div className="map-source-summary">
        <div><strong>{mode === 'api' && meta ? meta.source : mode === 'fallback' ? 'Illustrative demonstration data' : 'Connecting to directory'}</strong><span>{mode === 'api' && meta ? `Snapshot ${meta.snapshotLabel} · ${meta.loaded} records loaded on page ${meta.page} of ${meta.totalPages}` : mode === 'fallback' ? `${demoStations.length} synthetic examples; not verified station listings` : 'Loading source information'}</span></div>
        <details className="map-source-details"><summary>Source and limitations <ChevronDown size={15} aria-hidden="true" /></summary>
          {mode === 'api' && meta ? <><p>{meta.publisher}. {meta.attribution}</p><p>{meta.served_from === 'live_upstream' ? 'The online directory is queried through an upstream API.' : 'The local snapshot is served from the application database.'} The query contains {meta.totalAvailable.toLocaleString('en-IN')} records. Search and vehicle filters apply to the currently loaded page. This directory does not verify live charger availability.</p></> : <p>{mode === 'fallback' ? 'The live directory is unavailable. Displayed examples are synthetic and must not be used as official station records.' : 'Source information will appear after the directory responds.'}</p>}
        </details>
      </div>
      {mode === 'fallback' && <span className="fallback-tag">DEMO FALLBACK</span>}
      {nearbyActive && userLocation && <span className="fallback-tag" style={{ background: '#1a73e8', color: '#fff' }}>GPS NEARBY ({nearbyRadius} KM)</span>}
      {meta?.served_from === 'live_upstream' && <span className="fallback-tag" style={{ background: '#059669', color: '#fff' }}>LIVE UPSTREAM API</span>}
      {meta?.served_from === 'local_snapshot' && <span className="fallback-tag" style={{ background: '#2563eb', color: '#fff' }}>OFFLINE DB SNAPSHOT</span>}
    </div>
  </div>
}
