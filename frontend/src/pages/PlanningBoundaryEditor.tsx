import { useEffect, useState } from 'react'
import L from 'leaflet'
import { CircleMarker, GeoJSON, MapContainer, Polygon, Polyline, useMap, useMapEvents } from 'react-leaflet'
import ResilientTileLayer from '../components/ResilientTileLayer'
import { getProjectStateBoundary, saveProjectPlanningBoundary, type Project } from '../services/projectsApi'

type Point = [number, number]

function orient(a: Point, b: Point, c: Point) {
  return (b[1] - a[1]) * (c[0] - a[0]) - (b[0] - a[0]) * (c[1] - a[1])
}

function crossedFourCorners(points: Point[]) {
  if (points.length !== 4) return false
  const crosses = (a: Point, b: Point, c: Point, d: Point) =>
    orient(a, b, c) * orient(a, b, d) < 0 && orient(c, d, a) * orient(c, d, b) < 0
  return crosses(points[0], points[1], points[2], points[3]) ||
    crosses(points[1], points[2], points[3], points[0])
}

function orderFourCorners(points: Point[]) {
  const centre: Point = [points.reduce((sum, point) => sum + point[0], 0) / 4,
    points.reduce((sum, point) => sum + point[1], 0) / 4]
  return [...points].sort((a, b) => Math.atan2(a[0] - centre[0], a[1] - centre[1]) -
    Math.atan2(b[0] - centre[0], b[1] - centre[1]))
}

function FitArea({ boundary, points }: { boundary: GeoJSON.FeatureCollection; points: Point[] }) {
  const map = useMap()
  useEffect(() => {
    const bounds = points.length >= 3 ? L.latLngBounds(points) : L.geoJSON(boundary).getBounds()
    if (bounds.isValid()) map.fitBounds(bounds, { padding: [24, 24] })
  }, [map, boundary])
  return null
}

function AddCorner({ onAdd }: { onAdd: (point: Point) => void }) {
  useMapEvents({ click: (event) => onAdd([event.latlng.lat, event.latlng.lng]) })
  return null
}

export default function PlanningBoundaryEditor({ project, onSaved, onCancel }: {
  project: Project; onSaved: (project: Project) => void; onCancel?: () => void
}) {
  const [stateBoundary, setStateBoundary] = useState<GeoJSON.FeatureCollection | null>(null)
  const [points, setPoints] = useState<Point[]>(() => project.planning_boundary_geojson?.coordinates[0]
    ?.slice(0, -1).map(([lon, lat]) => [lat, lon]) || [])
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    void getProjectStateBoundary(project.id).then(setStateBoundary).catch((reason: Error) => setError(reason.message))
  }, [project.id, project.state])

  async function save() {
    if (points.length < 3) return
    if (crossedFourCorners(points)) {
      setPoints(orderFourCorners(points))
      setError('The corners crossed. Review the corrected shaded area, then click Save again.')
      return
    }
    setSaving(true); setError('')
    const ring = [...points, points[0]].map(([lat, lon]) => [lon, lat])
    try {
      const updated = await saveProjectPlanningBoundary(project.id, { type: 'Polygon', coordinates: [ring] })
      onSaved(updated)
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Could not save this planning area.') }
    finally { setSaving(false) }
  }

  function addCorner(point: Point) {
    if (points.length >= 100) return
    const next = [...points, point]
    if (crossedFourCorners(next)) {
      setPoints(orderFourCorners(next))
      setError('The corners crossed, so they were reordered. Check the shaded area before saving.')
    } else {
      setPoints(next)
      setError('')
    }
  }

  const areaName = project.geography_type === 'city' ? 'city study area'
    : project.geography_type === 'highway_corridor' ? 'highway corridor' : 'custom study area'
  return <section className="private-section planning-boundary-editor">
    <div className="private-section-head"><div><h2>Define {areaName}</h2>
      <p>Click around the area to draw its boundary. Analysis will use the saved polygon.</p></div></div>
    <div className="planning-boundary-map" aria-label={`Draw ${areaName} on the map`}>
      {stateBoundary ? <MapContainer center={[22, 79]} zoom={5} maxZoom={19} style={{ width: '100%', height: '100%' }}>
        <ResilientTileLayer preferOpenStreetMap />
        <FitArea boundary={stateBoundary} points={points} />
        <AddCorner onAdd={addCorner} />
        <GeoJSON data={stateBoundary} interactive={false} style={{ color: '#315b7b', weight: 2, fillOpacity: 0 }} />
        {points.length >= 3 && <Polygon positions={points} interactive={false}
          pathOptions={{ color: '#087c68', fillColor: '#0b9e80', fillOpacity: .18, weight: 2 }} />}
        {points.length === 2 && <Polyline positions={points} interactive={false} pathOptions={{ color: '#087c68', weight: 2 }} />}
        {points.map(([lat, lon], index) => <CircleMarker key={`${index}-${lat}-${lon}`} center={[lat, lon]} radius={4}
          interactive={false} pathOptions={{ color: '#fff', fillColor: '#087c68', fillOpacity: 1, weight: 1 }} />)}
      </MapContainer> : <p className="planning-boundary-loading">{error || 'Loading the state map…'}</p>}
    </div>
    <div className="planning-boundary-actions">
      <span>{points.length} corners</span>
      <button type="button" disabled={!points.length} onClick={() => setPoints((current) => current.slice(0, -1))}>Undo corner</button>
      <button type="button" disabled={!points.length} onClick={() => setPoints([])}>Clear</button>
      {onCancel && <button type="button" onClick={onCancel}>Cancel</button>}
      <button type="button" className="private-primary" disabled={saving || points.length < 3} onClick={() => void save()}>{saving ? 'Saving…' : 'Save area and open GIS map'}</button>
    </div>
    {error && <p className="private-error" role="alert">{error}</p>}
    <p className="private-form-hint">Officer-defined area: its boundary and candidate sites require field verification. For a corridor, trace a narrow area along the route.</p>
  </section>
}
