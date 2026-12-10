import { lazy, Suspense, useEffect, useMemo, useRef, useState, type MutableRefObject } from 'react'
import L from 'leaflet'
import { Expand, Focus, LocateFixed, MapPin, Shrink } from 'lucide-react'
import { Circle, CircleMarker, GeoJSON, MapContainer, Marker, Popup, useMap, useMapEvents } from 'react-leaflet'
import ResilientTileLayer from '../components/ResilientTileLayer'
import AdaptiveSatelliteLayer from '../components/AdaptiveSatelliteLayer'
import NearbyCostEstimate from './NearbyCostEstimate'
import CandidateCostPopup from './CandidateCostPopup'
import type { GisCandidate, GisCell, GisLayers } from '../services/gisApi'
import type { ProjectSettings } from '../services/projectsApi'
import type { Map3DControls } from './ProjectGisMap3D'

const ProjectGisMap3D = lazy(() => import('./ProjectGisMap3D'))

export type GisVisibility = { boundary: boolean; districts: boolean; chargers: boolean; borderChargers: boolean; gaps: boolean; roads: boolean; candidates: boolean; pois: boolean }
type MapCamera = { latitude: number; longitude: number; zoom: number }

function FitBoundary({ boundary, cameraRef, sites, focus }: { boundary: GeoJSON.FeatureCollection; cameraRef: MutableRefObject<MapCamera | null>; sites: GisCandidate[]; focus: 'project' | 'sites' }) {
  const map = useMap()
  useEffect(() => {
    const camera = cameraRef.current
    if (camera) { map.setView([camera.latitude, camera.longitude], camera.zoom); return }
    const bounds = focus === 'sites' && sites.length ? L.latLngBounds(sites.map((item) => [item.latitude, item.longitude] as [number, number])) : L.geoJSON(boundary).getBounds()
    map.fitBounds(bounds, { padding: [48, 48], maxZoom: 13 })
  }, [map, boundary, cameraRef, sites, focus])
  return null
}

function RememberCamera({ cameraRef }: { cameraRef: MutableRefObject<MapCamera | null> }) {
  const map = useMap()
  useMapEvents({ moveend: () => { const center = map.getCenter(); cameraRef.current = { latitude: center.lat, longitude: center.lng, zoom: map.getZoom() } } })
  return null
}

function FocusCandidate({ candidate }: { candidate: GisCandidate | null }) {
  const map = useMap()
  useEffect(() => { if (candidate) map.setView([candidate.latitude, candidate.longitude], Math.max(12, map.getZoom())) }, [map, candidate])
  return null
}

function MapClick({ onPick }: { onPick?: (point: { latitude: number; longitude: number }) => void }) {
  useMapEvents({ click: (event) => onPick?.({ latitude: event.latlng.lat, longitude: event.latlng.lng }) })
  return null
}

function ZoomLevel({ onChange }: { onChange: (zoom: number) => void }) {
  const map = useMap()
  useMapEvents({ zoomend: () => onChange(map.getZoom()) })
  return null
}

function MapAttribution() {
  const map = useMap()
  useEffect(() => { map.attributionControl.setPrefix(false) }, [map])
  return null
}

function PoiPoints({ pois }: { pois: GisLayers['pois'] }) {
  const map = useMap()
  const [zoom, setZoom] = useState(map.getZoom())
  useMapEvents({ zoomend: () => setZoom(map.getZoom()) })
  if (zoom < 11) return null
  return <>{pois.map((poi) => <CircleMarker key={poi.osm_id} center={[poi.latitude, poi.longitude]} radius={3}
    pathOptions={{ color: '#6b7280', fillColor: '#8b97a7', fillOpacity: .65, weight: 1, bubblingMouseEvents: false }}>
    <Popup>{poi.name || 'Mapped activity POI'}<br />OSM {poi.osm_id}</Popup>
  </CircleMarker>)}</>
}

const candidatePinSvg = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="7" y="3" width="9" height="15" rx="1.5"/><path d="M10 8h3M11.5 18v3M8 21h8M16 8h2l1 2v5"/></svg>'
function candidateIcon(candidate: GisCandidate, selected: boolean, zoom: number): L.DivIcon {
  const status = candidate.is_active === false || candidate.recommendation_status === 'rejected' ? 'inactive'
    : candidate.source_type === 'officer_manual' ? 'manual'
      : candidate.recommendation_status === 'shortlisted' ? 'shortlisted' : 'recommended'
  const compact = zoom < 12 && !selected
  const size = selected ? 38 : compact ? 26 : 34
  return L.divIcon({
    className: `project-gis-site-icon ${status}${compact ? ' compact' : ''}${selected ? ' selected' : ''}`,
    html: `<span class="project-gis-site-pin">${candidatePinSvg}</span>`,
    iconSize: [size, size], iconAnchor: [size / 2, size], popupAnchor: [0, -size + 3],
  })
}

function clusterIcon(count: number): L.DivIcon {
  return L.divIcon({ className: 'project-gis-cluster-icon', html: `<span>${count}</span>`,
    iconSize: [38, 38], iconAnchor: [19, 19] })
}

const radiusOptions = [3, 5, 10, 15, 25, 50]
type MapPoint = { latitude: number; longitude: number }
const withinRadius = (origin: MapPoint, point: MapPoint, radiusKm: number) =>
  L.latLng(origin.latitude, origin.longitude).distanceTo([point.latitude, point.longitude]) <= radiusKm * 1000

export default function ProjectGisMap({ layers, cells, candidates, selected, onSelect, onRemove, visibility, preferences, onPick, picked, candidateNotice, budgetInr }:
  { layers: GisLayers; cells: GisCell[]; candidates: GisCandidate[]; selected: GisCandidate | null
    onSelect: (candidate: GisCandidate) => void; onRemove?: (candidate: GisCandidate) => void; visibility: GisVisibility; preferences: ProjectSettings['map']
    onPick?: (point: { latitude: number; longitude: number }) => void
    picked: { latitude: number; longitude: number } | null; candidateNotice: string | null; budgetInr: number }) {
  const center = useMemo(() => L.geoJSON(layers.boundary).getBounds().getCenter(), [layers.boundary])
  const mapRef = useRef<L.Map | null>(null)
  const mapShellRef = useRef<HTMLDivElement | null>(null)
  const cameraRef = useRef<MapCamera | null>(null)
  const map3DRef = useRef<Map3DControls | null>(null)
  const [viewMode, setViewMode] = useState<'2d' | '3d'>(preferences.view_mode)
  const [webglError, setWebglError] = useState(false)
  const [extrusion, setExtrusion] = useState(false)
  const [terrain, setTerrain] = useState(true)
  const [terrainUnavailable, setTerrainUnavailable] = useState(false)
  const [buildings, setBuildings] = useState(true)
  const [buildingsUnavailable, setBuildingsUnavailable] = useState(false)
  const [isFullscreen, setIsFullscreen] = useState(false)
  const [fullscreenError, setFullscreenError] = useState('')
  const [basemap, setBasemap] = useState<'street' | 'satellite'>(preferences.basemap)
  const [zoom, setZoom] = useState(9)
  const [tilesUnavailable, setTilesUnavailable] = useState(false)
  const [userLocation, setUserLocation] = useState<MapPoint | null>(null)
  const [radiusKm, setRadiusKm] = useState(10)
  const [locating, setLocating] = useState(false)
  const [locationError, setLocationError] = useState('')
  const [selectedCellId, setSelectedCellId] = useState<string | null>(null)
  const cellLookup = useMemo(() => new Map(cells.map((cell) => [cell.cell_id, cell])), [cells])
  const selectedCell = selectedCellId ? cellLookup.get(selectedCellId) : null
  const gapLayerKey = useMemo(() => cells.map((cell) => `${cell.cell_id}:${cell.coverage_gap_score}`).join('|'), [cells])
  const highGapCount = cells.filter((cell) => cell.coverage_gap_score >= 70).length
  const moderateGapCount = cells.filter((cell) => cell.coverage_gap_score >= 50 && cell.coverage_gap_score < 70).length
  const lowerGapCount = cells.length - highGapCount - moderateGapCount
  const nearbyChargers = useMemo(() => userLocation
    ? layers.chargers.filter((item) => withinRadius(userLocation, item, radiusKm)) : layers.chargers,
    [layers.chargers, radiusKm, userLocation])
  const nearbyBorderChargers = useMemo(() => userLocation
    ? layers.nearby_chargers.filter((item) => withinRadius(userLocation, item, radiusKm)) : layers.nearby_chargers,
    [layers.nearby_chargers, radiusKm, userLocation])
  const nearbyCandidates = useMemo(() => userLocation
    ? candidates.filter((item) => item.is_active !== false && item.recommendation_status !== 'rejected' && withinRadius(userLocation, item, radiusKm))
    : candidates, [candidates, radiusKm, userLocation])
  const activeSites = useMemo(() => candidates.filter((item) => item.is_active !== false && item.recommendation_status !== 'rejected'), [candidates])
  const candidateGroups = useMemo(() => {
    if (zoom >= 13) return nearbyCandidates.map((candidate) => [candidate])
    const groups = new Map<string, GisCandidate[]>()
    for (const candidate of nearbyCandidates) {
      const pixel = L.CRS.EPSG3857.latLngToPoint(L.latLng(candidate.latitude, candidate.longitude), zoom)
      const key = candidate.candidate_id === selected?.candidate_id ? `selected-${candidate.candidate_id}`
        : `${Math.floor(pixel.x / 48)}:${Math.floor(pixel.y / 48)}`
      const group = groups.get(key) || []
      group.push(candidate)
      groups.set(key, group)
    }
    return [...groups.values()]
  }, [nearbyCandidates, selected?.candidate_id, zoom])
  function focusGroup(group: GisCandidate[]) {
    const bounds = L.latLngBounds(group.map((item) => [item.latitude, item.longitude] as [number, number]))
    mapRef.current?.fitBounds(bounds, { padding: [80, 80], maxZoom: 13 })
  }
  function focusSites() {
    if (!activeSites.length) return
    if (viewMode === '3d') { map3DRef.current?.fitSites(activeSites); return }
    if (activeSites.length === 1) { mapRef.current?.setView([activeSites[0].latitude, activeSites[0].longitude], 12); return }
    const bounds = L.latLngBounds(activeSites.map((item) => [item.latitude, item.longitude] as [number, number]))
    mapRef.current?.fitBounds(bounds, { padding: [35, 35], maxZoom: 13 })
  }
  function focusNearby(point: MapPoint, radius: number) {
    if (viewMode === '3d') { map3DRef.current?.fitRadius(point, radius); return }
    mapRef.current?.fitBounds(L.circle([point.latitude, point.longitude], { radius: radius * 1000 }).getBounds(),
      { padding: [35, 35], maxZoom: 13 })
  }
  function switchView(mode: '2d' | '3d') {
    if (mode === '3d') {
      try {
        const canvas = document.createElement('canvas')
        if (!canvas.getContext('webgl2') && !canvas.getContext('webgl')) { setWebglError(true); return }
      } catch { setWebglError(true); return }
    }
    setWebglError(false); setViewMode(mode)
  }
  useEffect(() => {
    const onFullscreenChange = () => {
      setIsFullscreen(document.fullscreenElement === mapShellRef.current)
      requestAnimationFrame(() => {
        mapRef.current?.invalidateSize()
        map3DRef.current?.resize()
      })
    }
    document.addEventListener('fullscreenchange', onFullscreenChange)
    return () => document.removeEventListener('fullscreenchange', onFullscreenChange)
  }, [])
  async function toggleFullscreen() {
    setFullscreenError('')
    try {
      if (document.fullscreenElement === mapShellRef.current) await document.exitFullscreen()
      else if (mapShellRef.current?.requestFullscreen) await mapShellRef.current.requestFullscreen()
      else throw new Error('Fullscreen unsupported')
    } catch { setFullscreenError('Fullscreen is unavailable in this browser.') }
  }
  function locate() {
    if (!navigator.geolocation) { setLocationError('Location is unavailable in this browser.'); return }
    setLocating(true); setLocationError('')
    navigator.geolocation.getCurrentPosition((position) => {
      const point = { latitude: position.coords.latitude, longitude: position.coords.longitude }
      setUserLocation(point); setLocating(false); focusNearby(point, radiusKm)
    }, (reason) => {
      setLocating(false)
      setLocationError(reason.code === 1 ? 'Location permission was denied. Allow location access in your browser and try again.'
        : reason.code === 3 ? 'Location request timed out. Try again.' : 'Your location could not be determined. Try again.')
    }, { enableHighAccuracy: true, timeout: 12000, maximumAge: 60000 })
  }
  const gaps = useMemo<GeoJSON.FeatureCollection>(() => ({ type: 'FeatureCollection', features: cells.map((cell) => ({
    type: 'Feature', properties: { gap: cell.coverage_gap_score, cell_id: cell.cell_id }, geometry: cell.geometry,
  })) }), [cells])
  const roads = useMemo<GeoJSON.FeatureCollection>(() => ({ type: 'FeatureCollection', features: layers.roads.map((road) => ({
    type: 'Feature', properties: { highway: road.highway, ref: road.ref }, geometry: road.geometry,
  })) }), [layers.roads])
  return <><div id="project-gis-map" className="project-gis-map" ref={mapShellRef}>
    <div className="project-gis-map-counts" role="status"><span><i className="gis-legend-charger" />{nearbyChargers.length} chargers inside</span><span><i className="gis-legend-border-charger" />{nearbyBorderChargers.length} across border</span><span><i className="gis-legend-candidate" />{nearbyCandidates.filter((item) => item.is_active !== false && item.recommendation_status !== 'rejected').length} {userLocation ? 'nearby planning' : 'active'} candidates</span>{candidateNotice && !userLocation && <small>{candidateNotice}</small>}</div>
    <div className="project-gis-map-controls" aria-label="Map view controls">
      <div className="project-gis-view-toggle" role="group" aria-label="Map view"><button type="button" aria-pressed={viewMode === '2d'} className={viewMode === '2d' ? 'active' : ''} onClick={() => switchView('2d')}>2D</button><button type="button" aria-pressed={viewMode === '3d'} className={viewMode === '3d' ? 'active' : ''} onClick={() => switchView('3d')}>3D</button></div>
      <div className="project-gis-basemaps"><button type="button" className={basemap === 'street' ? 'active' : ''} onClick={() => { setBasemap('street'); setTilesUnavailable(false) }}>Street</button><button type="button" className={basemap === 'satellite' ? 'active' : ''} onClick={() => { setBasemap('satellite'); setTilesUnavailable(false) }}>Satellite</button></div>
      <span className="project-gis-control-divider" aria-hidden="true" />
      <button type="button" aria-pressed={isFullscreen} onClick={() => void toggleFullscreen()}>{isFullscreen ? <Shrink size={15} aria-hidden="true" /> : <Expand size={15} aria-hidden="true" />}{isFullscreen ? 'Exit fullscreen' : 'Fullscreen'}</button>
      <button type="button" disabled={locating} onClick={locate}><LocateFixed size={15} aria-hidden="true" />{locating ? 'Locating…' : userLocation ? 'Update location' : 'Locate me'}</button>
      <button type="button" onClick={() => viewMode === '3d' ? map3DRef.current?.fitProject() : mapRef.current?.fitBounds(L.geoJSON(layers.boundary).getBounds(), { padding: [48, 48], maxZoom: 13 })}><Focus size={15} aria-hidden="true" />Project area</button>
      {activeSites.length > 0 && <button type="button" onClick={focusSites}><MapPin size={15} aria-hidden="true" />Candidate sites</button>}
      {viewMode === '3d' && <label className="project-gis-3d-option" title="Gap cells appear below zoom 15; height represents the saved gap score"><input type="checkbox" checked={extrusion} onChange={(event) => setExtrusion(event.target.checked)} />Extrude gaps</label>}
      {viewMode === '3d' && <label className="project-gis-3d-option" title={terrainUnavailable ? 'Terrain source unavailable' : 'Elevation tiles'}><input type="checkbox" checked={terrain} disabled={terrainUnavailable} onChange={(event) => setTerrain(event.target.checked)} />Terrain</label>}
      {viewMode === '3d' && <label className="project-gis-3d-option" title="Show mapped OSM building footprints at zoom 15+. Height is illustrative where source height is unavailable."><input type="checkbox" checked={buildings} onChange={(event) => { setBuildings(event.target.checked); setBuildingsUnavailable(false) }} />Buildings</label>}
    </div>
    {fullscreenError && <div className="project-gis-3d-error" role="alert">{fullscreenError}</div>}
    {webglError && <div className="project-gis-3d-error" role="alert">3D view is not available on this device or browser. Continue using the 2D map.</div>}
    {viewMode === '3d' && buildingsUnavailable && <div className="project-gis-tile-notice" role="status">Building tiles could not load. Turn Buildings off and on to retry.</div>}
    {tilesUnavailable && <div className="project-gis-tile-notice" role="status">Map background unavailable. Boundary and candidate layers remain available.</div>}
    {onPick && <div className="project-gis-pick-notice" role="status">Click the map to choose a manual planning point.</div>}
    {viewMode === '3d' ? <Suspense fallback={<div className="project-gis-3d-loading" role="status">Loading 3D map…</div>}><ProjectGisMap3D key={`${basemap}-${layers.boundary.metadata?.shape_id || ''}`} ref={map3DRef}
      layers={layers} cells={cells} candidates={nearbyCandidates} selected={selected} onSelect={onSelect} onRemove={onRemove} visibility={visibility}
      onPick={onPick} picked={picked} userLocation={userLocation} radiusKm={radiusKm} budgetInr={budgetInr} basemap={basemap}
      initialCamera={cameraRef.current} initialFocus={preferences.focus} onCamera={(camera) => { cameraRef.current = camera }} zoom={zoom}
      extrusion={extrusion} terrain={terrain} buildings={buildings} onTerrainUnavailable={() => { setTerrain(false); setTerrainUnavailable(true) }}
      onBuildingsUnavailable={() => setBuildingsUnavailable(true)}
      onZoom={setZoom}
      onMapError={() => { setWebglError(true); setViewMode('2d') }} /></Suspense> :
    <MapContainer ref={mapRef} center={[center.lat, center.lng]} zoom={9} maxZoom={19} zoomControl={false} style={{ height: '100%', width: '100%' }} scrollWheelZoom>
      {basemap === 'street' ? <ResilientTileLayer preferOpenStreetMap onTilesStatusChange={setTilesUnavailable} />
        : <AdaptiveSatelliteLayer onTilesStatusChange={setTilesUnavailable} />}
      <FitBoundary boundary={layers.boundary} cameraRef={cameraRef} sites={activeSites} focus={preferences.focus} />
      <RememberCamera cameraRef={cameraRef} />
      <MapAttribution />
      <ZoomLevel onChange={setZoom} />
      <FocusCandidate candidate={selected} />
      <MapClick onPick={onPick} />
      {visibility.gaps && zoom < 15 && cells.length > 0 && <GeoJSON key={`gaps-${gapLayerKey}-${basemap}`} data={gaps}
        onEachFeature={(feature, layer) => layer.on('click', () => setSelectedCellId(String(feature.properties?.cell_id || '')))} style={(feature) => {
        const value = Number(feature?.properties?.gap || 0)
        const highlighted = feature?.properties?.cell_id === selectedCellId
        return { color: value >= 70 ? '#bd4a38' : value >= 50 ? '#d58d2b' : '#61a58b', weight: highlighted ? 2 : .6, opacity: highlighted ? 1 : .68,
          fillColor: value >= 70 ? '#e88769' : value >= 50 ? '#f1c26f' : '#88c5a8', fillOpacity: highlighted ? .3 : basemap === 'satellite' ? .12 : .27 }
      }} />}
      {visibility.roads && layers.roads.length > 0 && <GeoJSON data={roads} style={{ color: '#536bb5', weight: 2, opacity: .78 }} />}
      {visibility.districts && layers.district_boundaries?.features.length > 0 && <GeoJSON data={layers.district_boundaries}
        style={{ color: '#3b6780', weight: 1, opacity: .68, fillOpacity: 0 }}
        onEachFeature={(feature, layer) => layer.bindTooltip(String(feature.properties?.shapeName || 'District'), { sticky: true })} />}
      {visibility.boundary && <GeoJSON data={layers.boundary} style={{ color: '#254a68', weight: 2.5, fillOpacity: 0 }} />}
      {userLocation && <><Circle center={[userLocation.latitude, userLocation.longitude]} radius={radiusKm * 1000} interactive={false}
        pathOptions={{ color: '#2563eb', fillColor: '#2563eb', fillOpacity: .07, weight: 1.5, dashArray: '6 5' }} />
        <CircleMarker center={[userLocation.latitude, userLocation.longitude]} radius={7}
          pathOptions={{ color: '#fff', fillColor: '#2563eb', fillOpacity: 1, weight: 2, bubblingMouseEvents: false }}>
          <Popup>Your location · {radiusKm} km planning search radius</Popup>
        </CircleMarker></>}
      {visibility.pois && <PoiPoints pois={layers.pois} />}
      {visibility.chargers && nearbyChargers.map((charger) => <CircleMarker key={charger.id} center={[charger.latitude, charger.longitude]}
        radius={6} pathOptions={{ color: '#0f5f77', fillColor: '#1599b8', fillOpacity: .9, weight: 2, bubblingMouseEvents: false }}>
        <Popup className="project-gis-point-popup"><strong>Known charger record</strong><p>{charger.name}</p><small>Source: {charger.source}</small><small>Already listed in the charger directory. Operational status is unverified.</small><small>For the cost of a new station, select a planning candidate point.</small></Popup>
      </CircleMarker>)}
      {visibility.borderChargers && nearbyBorderChargers.map((charger) => <CircleMarker key={`border-${charger.id}`} center={[charger.latitude, charger.longitude]}
        radius={6} pathOptions={{ color: '#0f5f77', fillColor: '#fff', fillOpacity: .85, weight: 2, bubblingMouseEvents: false }}>
        <Popup className="project-gis-point-popup"><strong>Charger record outside project area</strong><p>{charger.name}</p><small>{[charger.district, charger.state].filter(Boolean).join(', ') || charger.address || 'Location details unavailable'}</small><small>{charger.distance_to_boundary_km} km from the project border, straight-line.</small><small>Source: {charger.source}. Operational status is unverified.</small></Popup>
      </CircleMarker>)}
      {visibility.candidates && candidateGroups.map((group) => group.length > 1
        ? <Marker key={`cluster-${group.map((item) => item.candidate_id).join('-')}`}
            position={[group.reduce((sum, item) => sum + item.latitude, 0) / group.length,
              group.reduce((sum, item) => sum + item.longitude, 0) / group.length]}
            icon={clusterIcon(group.length)} title={`${group.length} potential sites. Click to zoom in.`}
            eventHandlers={{ click: () => focusGroup(group) }} />
        : (() => { const candidate = group[0]; return <Marker key={candidate.candidate_id}
        position={[candidate.latitude, candidate.longitude]} icon={candidateIcon(candidate, selected?.candidate_id === candidate.candidate_id, zoom)}
        eventHandlers={{ click: () => onSelect(candidate) }}>
        <Popup className="project-gis-point-popup"><strong>{candidate.name}</strong><p>Planning candidate · Suitability {candidate.suitability_score}/100 · {candidate.recommendation_status.replace(/_/g, ' ')}</p>
          <small>Potential charging site; land, grid connection and access need field verification.</small>
          {candidate.is_active === false || candidate.recommendation_status === 'rejected'
            ? <small>This candidate is inactive or rejected. Review its status before using it in a cost scenario.</small>
            : <CandidateCostPopup budgetInr={budgetInr} />}
          {candidate.source_type === 'officer_manual' && onRemove && <button type="button" className="project-gis-remove-manual" onClick={(event) => { event.stopPropagation(); onRemove(candidate) }}>Remove manual site</button>}</Popup>
      </Marker> })())}
      {picked && <CircleMarker center={[picked.latitude, picked.longitude]} radius={8}
        pathOptions={{ color: '#b45309', fillColor: '#fbbf24', fillOpacity: .85, weight: 2, bubblingMouseEvents: false }}>
        <Popup>Officer-selected point · confirm below the map</Popup>
      </CircleMarker>}
    </MapContainer>}
  </div>
    {cells.length > 0 && <section className="project-gis-gap-summary" aria-label="Gap score distribution">
      <div className="project-gis-gap-heading"><strong>Coverage gaps</strong><span>{cells.length} areas screened</span></div>
      <div className="project-gis-gap-track" role="img" aria-label={`${highGapCount} high, ${moderateGapCount} moderate, ${lowerGapCount} lower gap areas`}>
        <span className="gis-gap-high" style={{ width: `${highGapCount / cells.length * 100}%` }} />
        <span className="gis-gap-moderate" style={{ width: `${moderateGapCount / cells.length * 100}%` }} />
        <span className="gis-gap-lower" style={{ width: `${lowerGapCount / cells.length * 100}%` }} />
      </div>
      <div className="project-gis-gap-footer"><div className="project-gis-gap-values"><span><i className="gis-gap-high" />High <b>{highGapCount}</b></span><span><i className="gis-gap-moderate" />Moderate <b>{moderateGapCount}</b></span><span><i className="gis-gap-lower" />Lower <b>{lowerGapCount}</b></span></div>
        <details><summary>About gap scores</summary><p>Hexagons indicate coverage gaps, not buildable sites. Check land, access and power before selecting a location; coastal areas may include water.</p></details></div>
      {zoom >= 15 && <small className="project-gis-gap-zoom-note">Zoom out to see gap cells on the map.</small>}
    </section>}
    {selectedCell && <div className="project-gis-cell-detail" role="status"><div><strong>Selected gap cell · {selectedCell.coverage_gap_score}/100</strong><button type="button" onClick={() => setSelectedCellId(null)} aria-label="Close gap cell details">×</button></div>
      <p>{selectedCell.coverage_gap_score >= 70 ? 'High' : selectedCell.coverage_gap_score >= 50 ? 'Moderate' : 'Lower'} coverage gap · {selectedCell.existing_charger_count} known charger records inside this cell · Nearest known charger {selectedCell.nearest_charger_distance_km === null ? 'unavailable' : `${selectedCell.nearest_charger_distance_km} km away (straight-line)`}.</p>
      <small>This hexagon is not a proposed installation site. It may contain water. Road proximity and mapped activity also affect the score; directory records do not confirm current operation.</small>
    </div>}
    {locationError && <p className="project-gis-location-error" role="alert">{locationError}</p>}
    {userLocation && <section className="project-gis-nearby" aria-label="Nearby charging planning locations">
      <div className="project-gis-nearby-head"><div><strong>Near your location</strong><p>Showing project records within a straight-line radius. Candidate sites still require land, power and field checks.</p></div>
        <button type="button" onClick={() => { setUserLocation(null); setLocationError(''); if (viewMode === '3d') map3DRef.current?.fitProject(); else mapRef.current?.fitBounds(L.geoJSON(layers.boundary).getBounds(), { padding: [18, 18] }) }}>Clear radius</button></div>
      <div className="project-gis-radius" aria-label="Search radius"><span>Radius</span>{radiusOptions.map((radius) =>
        <button type="button" key={radius} className={radiusKm === radius ? 'active' : ''} aria-pressed={radiusKm === radius}
          onClick={() => { setRadiusKm(radius); focusNearby(userLocation, radius) }}>{radius} km</button>)}</div>
      <p className="project-gis-nearby-summary"><strong>{nearbyChargers.length}</strong> charger records inside the project <span>·</span> <strong>{nearbyBorderChargers.length}</strong> across its border <span>·</span> <strong>{nearbyCandidates.length}</strong> active planning candidates</p>
      {nearbyCandidates.length > 0 ? <ul className="project-gis-nearby-list">{nearbyCandidates.slice(0, 6).map((candidate) => <li key={candidate.candidate_id}>
        <span>{candidate.name}</span><small>{(L.latLng(userLocation.latitude, userLocation.longitude).distanceTo([candidate.latitude, candidate.longitude]) / 1000).toFixed(1)} km · suitability {candidate.suitability_score}/100</small>
      </li>)}{nearbyCandidates.length > 6 && <li className="project-gis-nearby-more">+ {nearbyCandidates.length - 6} more candidates on the map</li>}</ul>
        : <p className="project-gis-nearby-empty">No active planning candidates in this project are within {radiusKm} km of your location.</p>}
      <NearbyCostEstimate candidateCount={nearbyCandidates.length} budgetInr={budgetInr} />
    </section>}
  </>
}
