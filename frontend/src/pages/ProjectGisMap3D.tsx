import { forwardRef, useEffect, useImperativeHandle, useRef, useState } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import maplibregl, { type Map as MapLibreMap, type Marker } from 'maplibre-gl'
import 'maplibre-gl/dist/maplibre-gl.css'
import { registerAdaptiveSatelliteProtocol } from '../components/adaptiveSatellite'
import CandidateCostPopup from './CandidateCostPopup'
import type { GisCandidate, GisCell, GisLayers } from '../services/gisApi'
import type { GisVisibility } from './ProjectGisMap'

type Point = { latitude: number; longitude: number }
type MapCamera = Point & { zoom: number }
export type Map3DControls = { fitProject: () => void; fitSites: (points: Point[]) => void; fitRadius: (point: Point, radiusKm: number) => void; resize: () => void }
type Props = { layers: GisLayers; cells: GisCell[]; candidates: GisCandidate[]; selected: GisCandidate | null
  onSelect: (candidate: GisCandidate) => void; onRemove?: (candidate: GisCandidate) => void
  visibility: GisVisibility; onPick?: (point: Point) => void
  picked: Point | null; userLocation: Point | null; radiusKm: number; budgetInr: number
  initialCamera: MapCamera | null; initialFocus: 'project' | 'sites'; onCamera: (camera: MapCamera) => void; zoom: number
  basemap: 'street' | 'satellite'; extrusion: boolean; terrain: boolean; onTerrainUnavailable: () => void
  buildings: boolean; onBuildingsUnavailable: () => void
  onZoom: (zoom: number) => void; onMapError: () => void }

const boundsOf = (geometry: GeoJSON.Geometry, points: number[][] = []): number[][] => {
  if ('coordinates' in geometry) {
    const visit = (value: unknown): void => {
      if (!Array.isArray(value)) return
      if (typeof value[0] === 'number' && typeof value[1] === 'number') points.push(value as number[])
      else value.forEach(visit)
    }
    visit(geometry.coordinates)
  } else if (geometry.type === 'GeometryCollection') geometry.geometries.forEach((item) => boundsOf(item, points))
  return points
}

function projectBounds(layers: GisLayers): maplibregl.LngLatBounds {
  const bounds = new maplibregl.LngLatBounds()
  layers.boundary.features.forEach((feature) => boundsOf(feature.geometry).forEach(([lon, lat]) => bounds.extend([lon, lat])))
  return bounds
}

function fit3DBounds(map: MapLibreMap, bounds: maplibregl.LngLatBounds, duration: number, maxZoom?: number) {
  map.fitBounds(bounds, { padding: 48, pitch: map.getPitch() || 35, bearing: map.getBearing(), maxZoom, duration })
}

function radiusGeometry(point: Point, radiusKm: number): GeoJSON.FeatureCollection {
  const coordinates = Array.from({ length: 65 }, (_, index) => {
    const angle = index * Math.PI * 2 / 64
    return [point.longitude + radiusKm * Math.cos(angle) / (111.32 * Math.max(.1, Math.cos(point.latitude * Math.PI / 180))),
      point.latitude + radiusKm * Math.sin(angle) / 110.57]
  })
  return { type: 'FeatureCollection', features: [{ type: 'Feature', properties: {}, geometry: { type: 'Polygon', coordinates: [coordinates] } }] }
}

const candidateStatus = (candidate: GisCandidate) => candidate.is_active === false || candidate.recommendation_status === 'rejected' ? 'inactive'
  : candidate.source_type === 'officer_manual' ? 'manual' : candidate.recommendation_status === 'shortlisted' ? 'shortlisted' : 'recommended'
const pinSvg = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="7" y="3" width="9" height="15" rx="1.5"/><path d="M10 8h3M11.5 18v3M8 21h8M16 8h2l1 2v5"/></svg>'

const ProjectGisMap3D = forwardRef<Map3DControls, Props>(function ProjectGisMap3D(props, ref) {
  const { layers, cells, candidates, selected, visibility, picked, userLocation, radiusKm, budgetInr, basemap, extrusion, terrain } = props
  const containerRef = useRef<HTMLDivElement>(null)
  const mapRef = useRef<MapLibreMap | null>(null)
  const markerRef = useRef<Marker[]>([])
  const poiMarkerRef = useRef<Marker[]>([])
  const popupRoots = useRef<Root[]>([])
  const latest = useRef(props)
  latest.current = props
  const [ready, setReady] = useState(false)

  useImperativeHandle(ref, () => ({
    fitProject: () => { const map = mapRef.current; if (map) fit3DBounds(map, projectBounds(latest.current.layers), 550, 13) },
    fitSites: (points) => { const map = mapRef.current; if (!map || !points.length) return
      if (points.length === 1) { map.flyTo({ center: [points[0].longitude, points[0].latitude], zoom: 12, duration: 550 }); return }
      const bounds = new maplibregl.LngLatBounds()
      points.forEach((point) => bounds.extend([point.longitude, point.latitude]))
      fit3DBounds(map, bounds, 550, 13)
    },
    fitRadius: (point, radius) => { const map = mapRef.current; if (map) {
      const bounds = new maplibregl.LngLatBounds()
      boundsOf(radiusGeometry(point, radius).features[0].geometry).forEach(([lon, lat]) => bounds.extend([lon, lat]))
      fit3DBounds(map, bounds, 550, 13)
    } },
    resize: () => mapRef.current?.resize(),
  }), [])

  useEffect(() => {
    if (!containerRef.current) return
    registerAdaptiveSatelliteProtocol(maplibregl)
    const satelliteStyle: maplibregl.StyleSpecification = { version: 8, sources: { base: { type: 'raster',
      tiles: ['ev-esri://{z}/{x}/{y}'],
      tileSize: 256, maxzoom: 19,
      attribution: 'Imagery © Esri, Vantor, Earthstar Geographics, and the GIS User Community' } },
    layers: [{ id: 'base', type: 'raster', source: 'base' }] }
    const camera = latest.current.initialCamera
    const map = new maplibregl.Map({ container: containerRef.current,
      style: basemap === 'street' ? 'https://tiles.openfreemap.org/styles/bright' : satelliteStyle,
      center: camera ? [camera.longitude, camera.latitude] : projectBounds(layers).getCenter(), zoom: camera?.zoom || 9,
      pitch: basemap === 'satellite' ? 24 : 35, bearing: 8, maxPitch: 60, maxZoom: 19,
      anisotropicFilterPitch: 0, canvasContextAttributes: { antialias: true }, attributionControl: false })
    mapRef.current = map
    map.addControl(new maplibregl.AttributionControl({ compact: true }), 'bottom-right')
    map.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), 'bottom-right')
    const fail = () => latest.current.onMapError()
    map.on('webglcontextlost', fail)
    map.on('error', (event) => { if (/webgl|context/i.test(String(event.error?.message || ''))) fail() })
    map.on('click', (event) => {
      if (latest.current.onPick) latest.current.onPick({ latitude: event.lngLat.lat, longitude: event.lngLat.lng })
    })
    map.on('zoomend', () => { const center = map.getCenter(); latest.current.onCamera({ latitude: center.lat, longitude: center.lng, zoom: map.getZoom() }); latest.current.onZoom(map.getZoom()) })
    map.on('moveend', () => { const center = map.getCenter(); latest.current.onCamera({ latitude: center.lat, longitude: center.lng, zoom: map.getZoom() }) })
    map.once('load', () => {
      if (!camera) {
        const sites = latest.current.candidates.filter((item) => item.is_active !== false && item.recommendation_status !== 'rejected')
        const bounds = latest.current.initialFocus === 'sites' && sites.length
          ? new maplibregl.LngLatBounds() : projectBounds(layers)
        if (latest.current.initialFocus === 'sites') sites.forEach((item) => bounds.extend([item.longitude, item.latitude]))
        fit3DBounds(map, bounds, 0, 13)
      }
      setReady(true)
    })
    return () => { setReady(false); mapRef.current = null; map.remove() }
  }, [])

  useEffect(() => {
    const map = mapRef.current
    if (!map || !ready) return
    const gaps: GeoJSON.FeatureCollection = { type: 'FeatureCollection', features: cells.map((cell) => ({ type: 'Feature',
      properties: { cell_id: cell.cell_id, gap: cell.coverage_gap_score, color: cell.coverage_gap_score >= 70 ? '#e88769' : cell.coverage_gap_score >= 50 ? '#f1c26f' : '#88c5a8' }, geometry: cell.geometry })) }
    const roads: GeoJSON.FeatureCollection = { type: 'FeatureCollection', features: layers.roads.map((road) => ({ type: 'Feature',
      properties: { highway: road.highway, name: road.name || '' }, geometry: road.geometry })) }
    const source = (id: string, data: GeoJSON.FeatureCollection) => {
      const current = map.getSource(id) as maplibregl.GeoJSONSource | undefined
      if (current) current.setData(data)
      else map.addSource(id, { type: 'geojson', data })
    }
    source('project-boundary', layers.boundary)
    source('project-districts', layers.district_boundaries || { type: 'FeatureCollection', features: [] })
    source('project-gaps', gaps)
    source('project-roads', roads)
    source('search-radius', userLocation ? radiusGeometry(userLocation, radiusKm) : { type: 'FeatureCollection', features: [] })
    const add = (layer: maplibregl.LayerSpecification) => { if (!map.getLayer(layer.id)) map.addLayer(layer) }
    add({ id: 'search-radius-fill', type: 'fill', source: 'search-radius', paint: { 'fill-color': '#2563eb', 'fill-opacity': .08 } })
    add({ id: 'search-radius-line', type: 'line', source: 'search-radius', paint: { 'line-color': '#2563eb', 'line-width': 2, 'line-dasharray': [3, 2] } })
    add({ id: 'gap-fill', type: 'fill', source: 'project-gaps', maxzoom: 15, paint: { 'fill-color': ['get', 'color'], 'fill-opacity': basemap === 'satellite' ? .14 : .28 } })
    add({ id: 'gap-line', type: 'line', source: 'project-gaps', maxzoom: 15, paint: { 'line-color': ['get', 'color'], 'line-width': .8, 'line-opacity': .78 } })
    add({ id: 'gap-extrusion', type: 'fill-extrusion', source: 'project-gaps', maxzoom: 15, paint: { 'fill-extrusion-color': ['get', 'color'],
      'fill-extrusion-height': ['*', ['to-number', ['get', 'gap'], 0], 2], 'fill-extrusion-base': 0, 'fill-extrusion-opacity': .53 } })
    add({ id: 'roads', type: 'line', source: 'project-roads', paint: { 'line-color': '#536bb5', 'line-width': [
      'match', ['get', 'highway'], ['motorway', 'trunk'], 3, ['primary', 'secondary'], 2, 1.2], 'line-opacity': .82 } })
    add({ id: 'boundary-fill', type: 'fill', source: 'project-boundary', paint: { 'fill-color': '#2a5671', 'fill-opacity': .035 } })
    add({ id: 'district-lines', type: 'line', source: 'project-districts', paint: { 'line-color': '#3b6780', 'line-width': 1, 'line-opacity': .7 } })
    add({ id: 'boundary-line', type: 'line', source: 'project-boundary', paint: { 'line-color': '#254a68', 'line-width': 3 } })
    const show = (id: string, enabled: boolean) => map.setLayoutProperty(id, 'visibility', enabled ? 'visible' : 'none')
    show('gap-fill', visibility.gaps && !extrusion); show('gap-line', visibility.gaps && !extrusion)
    show('gap-extrusion', visibility.gaps && extrusion); show('roads', visibility.roads)
    show('boundary-fill', visibility.boundary); show('boundary-line', visibility.boundary)
    show('district-lines', visibility.districts)
    show('search-radius-fill', Boolean(userLocation)); show('search-radius-line', Boolean(userLocation))
    const gapClick = (event: maplibregl.MapLayerMouseEvent) => {
      const feature = event.features?.[0]
      if (!feature) return
      const score = Number(feature.properties?.gap || 0)
      new maplibregl.Popup({ maxWidth: '260px' }).setLngLat(event.lngLat).setText(`Coverage gap ${score}/100 · Visual screening cell, not a buildable site.`).addTo(map)
    }
    for (const id of ['gap-fill', 'gap-extrusion']) map.on('click', id, gapClick)
    return () => { for (const id of ['gap-fill', 'gap-extrusion']) map.off('click', id, gapClick) }
  }, [ready, layers, cells, visibility, extrusion, basemap, userLocation, radiusKm])

  useEffect(() => {
    const map = mapRef.current
    if (!map || !ready || !props.buildings) {
      if (map?.getLayer('osm-buildings')) map.setLayoutProperty('osm-buildings', 'visibility', 'none')
      return
    }
    try {
      const buildingSource = basemap === 'street' ? 'openmaptiles' : 'osm-buildings-source'
      if (basemap === 'satellite' && !map.getSource(buildingSource)) map.addSource(buildingSource, {
        type: 'vector', url: 'https://tiles.openfreemap.org/planet',
        attribution: '© OpenStreetMap contributors · OpenFreeMap',
      })
      const firstLabel = basemap === 'street' ? map.getStyle().layers.find((layer) => layer.type === 'symbol')?.id : undefined
      if (!map.getLayer('osm-buildings')) map.addLayer({
        id: 'osm-buildings', type: 'fill-extrusion', source: buildingSource, 'source-layer': 'building', minzoom: 15,
        filter: ['!=', ['get', 'hide_3d'], true],
        paint: { 'fill-extrusion-color': '#d6dcd9', 'fill-extrusion-opacity': .62,
          'fill-extrusion-height': ['max', 8, ['to-number', ['get', 'render_height'], 8]],
          'fill-extrusion-base': ['to-number', ['get', 'render_min_height'], 0] },
      }, firstLabel || (map.getLayer('gap-fill') ? 'gap-fill' : undefined))
      map.setLayoutProperty('osm-buildings', 'visibility', 'visible')
    } catch { latest.current.onBuildingsUnavailable(); return }
    const onError = (event: maplibregl.ErrorEvent) => {
      if (!/openfreemap|osm-buildings/i.test(String(event.error?.message || ''))) return
      if (map.getLayer('osm-buildings')) map.setLayoutProperty('osm-buildings', 'visibility', 'none')
      latest.current.onBuildingsUnavailable()
    }
    map.on('error', onError)
    return () => { map.off('error', onError) }
  }, [ready, props.buildings, basemap])

  useEffect(() => {
    const map = mapRef.current
    if (!map || !ready) return
    markerRef.current.forEach((item) => item.remove()); markerRef.current = []
    popupRoots.current.forEach((item) => item.unmount()); popupRoots.current = []
    const marker = (point: Point, className: string, popup?: HTMLElement, onClick?: () => void) => {
      const element = document.createElement('div')
      element.className = className
      if (className.includes('site-icon')) element.innerHTML = `<span class="project-gis-site-pin">${pinSvg}</span>`
      if (className.includes('cluster-icon')) element.innerHTML = `<span>${className.match(/count-(\d+)/)?.[1] || ''}</span>`
      if (onClick) element.addEventListener('click', (event) => { event.stopPropagation(); onClick() })
      const item = new maplibregl.Marker({ element, anchor: className.includes('site-icon') ? 'bottom' : 'center' })
        .setLngLat([point.longitude, point.latitude])
      if (popup) item.setPopup(new maplibregl.Popup({ offset: 20, maxWidth: '330px' }).setDOMContent(popup))
      item.addTo(map); markerRef.current.push(item)
      return item
    }
    if (visibility.chargers) layers.chargers.forEach((charger) => {
      const popup = document.createElement('div'); popup.className = 'project-gis-3d-popup'
      const title = document.createElement('strong'); title.textContent = 'Known charger record'
      const name = document.createElement('p'); name.textContent = charger.name
      const note = document.createElement('small'); note.textContent = `Source: ${charger.source}. Operational status unverified.`
      popup.append(title, name, note)
      marker(charger, 'project-gis-3d-charger', popup)
    })
    if (visibility.borderChargers) layers.nearby_chargers.forEach((charger) => {
      const popup = document.createElement('div'); popup.className = 'project-gis-3d-popup'
      const title = document.createElement('strong'); title.textContent = 'Charger outside project area'
      const name = document.createElement('p'); name.textContent = charger.name
      const note = document.createElement('small'); note.textContent = `${charger.distance_to_boundary_km} km from the project border · ${charger.source}`
      popup.append(title, name, note)
      marker(charger, 'project-gis-3d-charger border', popup)
    })
    const candidateGroups = new Map<string, GisCandidate[]>()
    if (visibility.candidates) candidates.forEach((candidate) => {
      const pixel = map.project([candidate.longitude, candidate.latitude])
      const key = props.zoom >= 13 || candidate.candidate_id === selected?.candidate_id
        ? candidate.candidate_id : `${Math.floor(pixel.x / 48)}:${Math.floor(pixel.y / 48)}`
      const group = candidateGroups.get(key) || []
      group.push(candidate)
      candidateGroups.set(key, group)
    })
    candidateGroups.forEach((group) => {
      if (group.length > 1) {
        const point = { latitude: group.reduce((sum, item) => sum + item.latitude, 0) / group.length,
          longitude: group.reduce((sum, item) => sum + item.longitude, 0) / group.length }
        marker(point, `project-gis-cluster-icon count-${group.length}`, undefined, () => {
          const bounds = new maplibregl.LngLatBounds()
          group.forEach((item) => bounds.extend([item.longitude, item.latitude]))
          fit3DBounds(map, bounds, 450, 13)
        })
        return
      }
      const candidate = group[0]
      const popup = document.createElement('div'); popup.className = 'project-gis-3d-popup'
      const root = createRoot(popup); popupRoots.current.push(root)
      root.render(<><strong>{candidate.name}</strong><p>Planning candidate · Suitability {candidate.suitability_score}/100 · {candidate.recommendation_status.replace(/_/g, ' ')}</p>
        <small>Potential charging site; land, grid connection and access need field verification.</small>
        {candidate.is_active === false || candidate.recommendation_status === 'rejected'
          ? <small>This candidate is inactive or rejected. Review its status before using it in a cost scenario.</small>
          : <CandidateCostPopup budgetInr={budgetInr} />}
        {candidate.source_type === 'officer_manual' && props.onRemove && <button type="button" className="project-gis-remove-manual"
          onClick={(event) => { event.stopPropagation(); latest.current.onRemove?.(candidate) }}>Remove manual site</button>}</>)
      const item = marker(candidate, `project-gis-site-icon ${candidateStatus(candidate)}${selected?.candidate_id === candidate.candidate_id ? ' selected' : ''}`,
        popup, () => latest.current.onSelect(candidate))
      if (selected?.candidate_id === candidate.candidate_id) item.togglePopup()
    })
    if (picked) marker(picked, 'project-gis-3d-picked')
    if (userLocation) marker(userLocation, 'project-gis-3d-location')
    return () => { markerRef.current.forEach((item) => item.remove()); markerRef.current = []
      popupRoots.current.forEach((item) => item.unmount()); popupRoots.current = [] }
  }, [ready, layers, candidates, selected, visibility, picked, userLocation, budgetInr, props.zoom, Boolean(props.onRemove)])

  useEffect(() => {
    poiMarkerRef.current.forEach((item) => item.remove())
    poiMarkerRef.current = []
    const map = mapRef.current
    if (!map || !ready || !visibility.pois || props.zoom < 11) return
    layers.pois.forEach((poi) => {
      const popup = document.createElement('div')
      popup.textContent = poi.name || 'Mapped activity POI'
      const element = document.createElement('div')
      element.className = 'project-gis-3d-poi'
      poiMarkerRef.current.push(new maplibregl.Marker({ element }).setLngLat([poi.longitude, poi.latitude])
        .setPopup(new maplibregl.Popup({ offset: 12 }).setDOMContent(popup)).addTo(map))
    })
    return () => { poiMarkerRef.current.forEach((item) => item.remove()); poiMarkerRef.current = [] }
  }, [ready, layers.pois, visibility.pois, props.zoom])

  useEffect(() => {
    const map = mapRef.current
    if (map && ready && selected) map.flyTo({ center: [selected.longitude, selected.latitude], zoom: Math.max(12, map.getZoom()), duration: 550 })
  }, [selected, ready])

  useEffect(() => {
    const map = mapRef.current
    if (!map || !ready) return
    if (!terrain) { if (map.getTerrain()) map.setTerrain(null); return }
    const enable = () => {
      if (!map.getSource('terrain-dem')) map.addSource('terrain-dem', { type: 'raster-dem', url: 'https://tiles.mapterhorn.com/tilejson.json', encoding: 'terrarium', tileSize: 512, maxzoom: 12 })
      map.setTerrain({ source: 'terrain-dem', exaggeration: 1 })
    }
    try { enable() } catch { latest.current.onTerrainUnavailable() }
    const onError = (event: maplibregl.ErrorEvent) => {
      if (!String(event.error?.message || '').includes('terrain') && !String(event.error?.message || '').includes('mapterhorn')) return
      map.setTerrain(null); latest.current.onTerrainUnavailable()
    }
    map.on('error', onError)
    return () => { map.off('error', onError) }
  }, [ready, terrain])

  return <div className="project-gis-3d" ref={containerRef} role="application" aria-label="3D project GIS map" />
})

export default ProjectGisMap3D
