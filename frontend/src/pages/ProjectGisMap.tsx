import { useEffect, useMemo, useRef, useState } from 'react'
import L from 'leaflet'
import { Circle, CircleMarker, GeoJSON, MapContainer, Popup, TileLayer, useMap, useMapEvents } from 'react-leaflet'
import ResilientTileLayer from '../components/ResilientTileLayer'
import NearbyCostEstimate from './NearbyCostEstimate'
import CandidateCostPopup from './CandidateCostPopup'
import type { GisCandidate, GisCell, GisLayers } from '../services/gisApi'

export type GisVisibility = { boundary: boolean; chargers: boolean; borderChargers: boolean; gaps: boolean; roads: boolean; candidates: boolean; pois: boolean }
const noBorderChargers: GisLayers['nearby_chargers'] = []

function FitBoundary({ boundary, nearbyChargers }: { boundary: GeoJSON.FeatureCollection; nearbyChargers: GisLayers['nearby_chargers'] }) {
  const map = useMap()
  useEffect(() => {
    const bounds = L.geoJSON(boundary).getBounds()
    nearbyChargers.forEach((charger) => bounds.extend([charger.latitude, charger.longitude]))
    map.fitBounds(bounds, { padding: [18, 18] })
  }, [map, boundary, nearbyChargers])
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

const candidateColor = (candidate: GisCandidate) => candidate.is_active === false ? '#8a929e'
  : candidate.source_type === 'officer_manual' ? '#c47b12'
  : candidate.recommendation_status === 'shortlisted' ? '#2563eb'
    : candidate.recommendation_status === 'rejected' ? '#8a929e' : '#0b8f70'

const radiusOptions = [3, 5, 10, 15, 25, 50]
type MapPoint = { latitude: number; longitude: number }
const withinRadius = (origin: MapPoint, point: MapPoint, radiusKm: number) =>
  L.latLng(origin.latitude, origin.longitude).distanceTo([point.latitude, point.longitude]) <= radiusKm * 1000

export default function ProjectGisMap({ layers, cells, candidates, selected, onSelect, visibility, onPick, picked, candidateNotice, budgetInr }:
  { layers: GisLayers; cells: GisCell[]; candidates: GisCandidate[]; selected: GisCandidate | null
    onSelect: (candidate: GisCandidate) => void; visibility: GisVisibility
    onPick?: (point: { latitude: number; longitude: number }) => void
    picked: { latitude: number; longitude: number } | null; candidateNotice: string | null; budgetInr: number }) {
  const center = useMemo(() => L.geoJSON(layers.boundary).getBounds().getCenter(), [layers.boundary])
  const mapRef = useRef<L.Map | null>(null)
  const [basemap, setBasemap] = useState<'street' | 'satellite'>('satellite')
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
  function focusNearby(point: MapPoint, radius: number) {
    mapRef.current?.fitBounds(L.circle([point.latitude, point.longitude], { radius: radius * 1000 }).getBounds(),
      { padding: [35, 35], maxZoom: 13 })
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
  return <><div id="project-gis-map" className="project-gis-map">
    <div className="project-gis-map-counts" role="status"><span><i className="gis-legend-charger" />{nearbyChargers.length} chargers inside</span><span><i className="gis-legend-border-charger" />{nearbyBorderChargers.length} across border</span><span><i className="gis-legend-candidate" />{nearbyCandidates.filter((item) => item.is_active !== false).length} {userLocation ? 'nearby planning' : 'active'} candidates</span>{candidateNotice && !userLocation && <small>{candidateNotice}</small>}</div>
    <div className="project-gis-map-controls" aria-label="Map view controls">
      <div className="project-gis-basemaps"><button type="button" className={basemap === 'street' ? 'active' : ''} onClick={() => { setBasemap('street'); setTilesUnavailable(false) }}>Street</button><button type="button" className={basemap === 'satellite' ? 'active' : ''} onClick={() => { setBasemap('satellite'); setTilesUnavailable(false) }}>Satellite</button></div>
      <button type="button" disabled={locating} onClick={locate}>{locating ? 'Locating…' : userLocation ? 'Update location' : 'Locate me'}</button>
      <button type="button" onClick={() => mapRef.current?.fitBounds(L.geoJSON(layers.boundary).getBounds(), { padding: [18, 18] })}>Project area</button>
      {layers.boundary.metadata?.shape_id === '76128533B74319098136622'
        ? <button type="button" onClick={() => mapRef.current?.setView([15.8528, 74.4987], 16)}>Belagavi city</button>
        : <button type="button" onClick={() => mapRef.current?.setView([center.lat, center.lng], 12)}>Area centre</button>}
    </div>
    {(tilesUnavailable || (basemap === 'street' && zoom >= 16)) && <div className="project-gis-tile-notice" role="status">{tilesUnavailable ? 'Map background unavailable. Boundary and candidate layers remain available.' : 'Building detail varies by area. Try Satellite or a different map location.'}</div>}
    {onPick && <div className="project-gis-pick-notice" role="status">Click the map to choose a manual planning point.</div>}
    <MapContainer ref={mapRef} center={[center.lat, center.lng]} zoom={9} maxZoom={18} zoomControl={false} style={{ height: '100%', width: '100%' }} scrollWheelZoom>
      {basemap === 'street' ? <ResilientTileLayer preferOpenStreetMap onTilesStatusChange={setTilesUnavailable} />
        : <TileLayer url="https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"
          attribution="Imagery &copy; Esri, Maxar, Earthstar Geographics, and the GIS User Community"
          maxNativeZoom={17} maxZoom={18} eventHandlers={{ tileload: () => setTilesUnavailable(false), tileerror: () => setTilesUnavailable(true) }} />}
      <FitBoundary boundary={layers.boundary} nearbyChargers={visibility.borderChargers ? layers.nearby_chargers : noBorderChargers} />
      <MapAttribution />
      <ZoomLevel onChange={setZoom} />
      <FocusCandidate candidate={selected} />
      <MapClick onPick={onPick} />
      {visibility.gaps && cells.length > 0 && <GeoJSON key={`gaps-${gapLayerKey}-${basemap}`} data={gaps}
        onEachFeature={(feature, layer) => layer.on('click', () => setSelectedCellId(String(feature.properties?.cell_id || '')))} style={(feature) => {
        const value = Number(feature?.properties?.gap || 0)
        const highlighted = feature?.properties?.cell_id === selectedCellId
        return { color: value >= 70 ? '#bd4a38' : value >= 50 ? '#d58d2b' : '#61a58b', weight: highlighted ? 2 : .6, opacity: highlighted ? 1 : .68,
          fillColor: value >= 70 ? '#e88769' : value >= 50 ? '#f1c26f' : '#88c5a8', fillOpacity: highlighted ? .3 : basemap === 'satellite' ? .12 : .27 }
      }} />}
      {visibility.roads && layers.roads.length > 0 && <GeoJSON data={roads} style={{ color: '#536bb5', weight: 2, opacity: .78 }} />}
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
      {visibility.candidates && nearbyCandidates.map((candidate) => <CircleMarker key={candidate.candidate_id}
        center={[candidate.latitude, candidate.longitude]} radius={selected?.candidate_id === candidate.candidate_id ? 10 : 6}
        pathOptions={{ color: candidateColor(candidate), fillColor: candidateColor(candidate), fillOpacity: candidate.is_active === false ? .3 : .85, weight: 2, bubblingMouseEvents: false }}
        eventHandlers={{ click: () => onSelect(candidate) }}>
        <Popup className="project-gis-point-popup"><strong>{candidate.name}</strong><p>Planning candidate · Suitability {candidate.suitability_score}/100 · {candidate.recommendation_status.replace(/_/g, ' ')}</p>
          {candidate.is_active === false || candidate.recommendation_status === 'rejected'
            ? <small>This candidate is inactive or rejected. Review its status before using it in a cost scenario.</small>
            : <CandidateCostPopup budgetInr={budgetInr} />}</Popup>
      </CircleMarker>)}
      {picked && <CircleMarker center={[picked.latitude, picked.longitude]} radius={8}
        pathOptions={{ color: '#b45309', fillColor: '#fbbf24', fillOpacity: .85, weight: 2, bubblingMouseEvents: false }}>
        <Popup>Officer-selected point · confirm below the map</Popup>
      </CircleMarker>}
    </MapContainer>
  </div>
    {cells.length > 0 && <div className="project-gis-gap-summary" aria-label="Gap score distribution">
      <strong>Gap score distribution</strong><span><i className="gis-gap-high" />High {highGapCount}</span><span><i className="gis-gap-moderate" />Moderate {moderateGapCount}</span><span><i className="gis-gap-lower" />Lower {lowerGapCount}</span>
      <small>Hexagons show charger coverage, not buildable land. Coastal boundary polygons can include water; use candidate markers for mapped locations and verify land, access and power before planning a station.</small>
    </div>}
    {selectedCell && <div className="project-gis-cell-detail" role="status"><div><strong>Selected gap cell · {selectedCell.coverage_gap_score}/100</strong><button type="button" onClick={() => setSelectedCellId(null)} aria-label="Close gap cell details">×</button></div>
      <p>{selectedCell.coverage_gap_score >= 70 ? 'High' : selectedCell.coverage_gap_score >= 50 ? 'Moderate' : 'Lower'} coverage gap · {selectedCell.existing_charger_count} known charger records inside this cell · Nearest known charger {selectedCell.nearest_charger_distance_km === null ? 'unavailable' : `${selectedCell.nearest_charger_distance_km} km away (straight-line)`}.</p>
      <small>This hexagon is not a proposed installation site. It may contain water. Road proximity and mapped activity also affect the score; directory records do not confirm current operation.</small>
    </div>}
    {locationError && <p className="project-gis-location-error" role="alert">{locationError}</p>}
    {userLocation && <section className="project-gis-nearby" aria-label="Nearby charging planning locations">
      <div className="project-gis-nearby-head"><div><strong>Near your location</strong><p>Showing project records within a straight-line radius. Candidate sites still require land, power and field checks.</p></div>
        <button type="button" onClick={() => { setUserLocation(null); setLocationError(''); mapRef.current?.fitBounds(L.geoJSON(layers.boundary).getBounds(), { padding: [18, 18] }) }}>Clear radius</button></div>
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
