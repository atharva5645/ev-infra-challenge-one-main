import { useEffect, useMemo, useState } from 'react'
import { CircleMarker, MapContainer, Marker, Polyline, Popup, useMap, useMapEvents } from 'react-leaflet'
import L from 'leaflet'
import ResilientTileLayer from '../ResilientTileLayer'
import type { TripRouteOption, TripStation } from '../../types/trip'

type TripMapProps = {
  origin: { name: string; lat: number; lon: number }
  destination: { name: string; lat: number; lon: number }
  routes: TripRouteOption[]
  selectedRouteId: string
  onSelectRoute: (routeId: string) => void
  focusedStationId?: string | null
  onSelectStation?: (stationId: string) => void
}

const fmt = (n: number, digits = 1) => n.toLocaleString('en-IN', { maximumFractionDigits: digits })

function endpointIcon(label: string, color: string) {
  return L.divIcon({
    className: 'trip-endpoint-icon-wrap',
    html: `<span class="trip-endpoint-pin" style="background:${color}">${label}</span>`,
    iconSize: [28, 28],
    iconAnchor: [14, 14],
  })
}

function stopNumberIcon(order: number) {
  return L.divIcon({
    className: 'trip-stop-icon-wrap',
    html: `<span class="trip-stop-pin">${order}</span>`,
    iconSize: [26, 26],
    iconAnchor: [13, 13],
  })
}

function clusterStationIcon(count: number) {
  return L.divIcon({
    className: 'station-cluster-wrap',
    html: `<span class="station-cluster" style="--cluster-color:#0b7d75">${count}</span>`,
    iconSize: [32, 32],
    iconAnchor: [16, 16],
  })
}

type StationCluster = {
  key: string
  lat: number
  lon: number
  items: TripStation[]
}

function clusterStations(stations: TripStation[], zoom: number): StationCluster[] {
  if (stations.length <= 30 || zoom >= 12) {
    return stations.map((st) => ({ key: st.id, lat: st.latitude, lon: st.longitude, items: [st] }))
  }
  const cellDeg = zoom <= 6 ? 0.35 : zoom <= 8 ? 0.16 : 0.06
  const buckets = new Map<string, TripStation[]>()
  for (const st of stations) {
    const key = `${Math.floor(st.latitude / cellDeg)}:${Math.floor(st.longitude / cellDeg)}`
    const arr = buckets.get(key)
    if (arr) arr.push(st)
    else buckets.set(key, [st])
  }
  return Array.from(buckets.entries()).map(([key, items]) => ({
    key,
    lat: items.reduce((sum, s) => sum + s.latitude, 0) / items.length,
    lon: items.reduce((sum, s) => sum + s.longitude, 0) / items.length,
    items,
  }))
}

function MapViewportSync({
  boundsPoints,
  focusedStation,
  onZoomChange,
}: {
  boundsPoints: [number, number][]
  focusedStation: TripStation | null
  onZoomChange: (zoom: number) => void
}) {
  const map = useMap()
  useMapEvents({
    zoomend: () => onZoomChange(map.getZoom()),
  })

  useEffect(() => {
    if (boundsPoints.length > 1) {
      map.fitBounds(boundsPoints, { padding: [28, 28], maxZoom: 11 })
    }
  }, [map, boundsPoints])

  useEffect(() => {
    if (focusedStation) {
      map.flyTo([focusedStation.latitude, focusedStation.longitude], Math.max(11, map.getZoom()), { duration: 0.5 })
    }
  }, [map, focusedStation])

  return null
}

export default function TripMap({
  origin,
  destination,
  routes,
  selectedRouteId,
  onSelectRoute,
  focusedStationId,
  onSelectStation,
}: TripMapProps) {
  const [zoom, setZoom] = useState(7)
  const selectedRoute = routes.find((r) => r.id === selectedRouteId) || routes[0]
  const alternatives = routes.filter((r) => r.id !== selectedRoute?.id)

  const boundsPoints = useMemo<[number, number][]>(() => {
    const pts: [number, number][] = [
      [origin.lat, origin.lon],
      [destination.lat, destination.lon],
    ]
    for (const r of routes) {
      // Sample route points for fast bounds calculation
      const step = Math.max(1, Math.floor(r.geometry.length / 40))
      for (let i = 0; i < r.geometry.length; i += step) {
        pts.push(r.geometry[i])
      }
      if (r.geometry.length > 0) pts.push(r.geometry[r.geometry.length - 1])
    }
    return pts
  }, [origin, destination, routes])

  const stopIds = useMemo(() => {
    return new Set((selectedRoute?.stops || []).map((s) => s.id))
  }, [selectedRoute])

  const nonStopStations = useMemo(() => {
    return (selectedRoute?.matching_stations || []).filter((s) => !stopIds.has(s.id))
  }, [selectedRoute, stopIds])

  const clusteredStations = useMemo(() => clusterStations(nonStopStations, zoom), [nonStopStations, zoom])

  const focusedStation = useMemo(() => {
    if (!focusedStationId || !selectedRoute) return null
    return selectedRoute.matching_stations.find((s) => s.id === focusedStationId) || null
  }, [focusedStationId, selectedRoute])

  const center: [number, number] = [
    (origin.lat + destination.lat) / 2,
    (origin.lon + destination.lon) / 2,
  ]

  return (
    <MapContainer className="trip-leaflet-map" center={center} zoom={zoom} scrollWheelZoom>
      <ResilientTileLayer />
      <MapViewportSync boundsPoints={boundsPoints} focusedStation={focusedStation} onZoomChange={setZoom} />

      {alternatives.map((alt) => (
        <Polyline
          key={alt.id}
          positions={alt.geometry}
          pathOptions={{ color: '#83919c', weight: 4, opacity: 0.72 }}
          eventHandlers={{ click: () => onSelectRoute(alt.id) }}
        >
          <Popup>
            <strong>{alt.summary}</strong><br />
            {fmt(alt.distance_km)} km · {Math.round(alt.drive_time_min)} min drive<br />
            Click to switch to this route
          </Popup>
        </Polyline>
      ))}

      {selectedRoute && (
        <Polyline
          positions={selectedRoute.geometry}
          pathOptions={{ color: '#078f85', weight: 6, opacity: 0.92 }}
        />
      )}

      {selectedRoute?.dead_zones.map((dz) => (
        dz.geometry.length >= 2 && (
          <Polyline
            key={dz.id}
            positions={dz.geometry}
            pathOptions={{
              color: dz.severity === 'dead_zone' ? '#dc2626' : '#d97706',
              weight: 7,
              opacity: 0.9,
              dashArray: '8 6',
            }}
          >
            <Popup>
              <strong>{dz.severity === 'dead_zone' ? 'Dead zone (beyond vehicle range)' : 'Tight stretch (needs full charge before entry)'}</strong><br />
              KM {dz.start_km}–{dz.end_km} ({dz.length_km} km gap)<br />
              {dz.advice}
            </Popup>
          </Polyline>
        )
      ))}

      {clusteredStations.map((cluster) => {
        if (cluster.items.length > 1) {
          return (
            <Marker
              key={cluster.key}
              position={[cluster.lat, cluster.lon]}
              icon={clusterStationIcon(cluster.items.length)}
            >
              <Popup>
                <strong>{cluster.items.length} nearby stations</strong><br />
                Zoom in to inspect individual chargers.
              </Popup>
            </Marker>
          )
        }
        const st = cluster.items[0]
        const isFocused = st.id === focusedStationId
        return (
          <CircleMarker
            key={st.id}
            center={[st.latitude, st.longitude]}
            radius={isFocused ? 8 : 5}
            pathOptions={{
              color: isFocused ? '#14563e' : '#ffffff',
              weight: isFocused ? 2.5 : 1.5,
              fillColor: st.matches_preference ? '#38b2ac' : '#94a3b8',
              fillOpacity: st.matches_preference ? 0.85 : 0.6,
            }}
            eventHandlers={{ click: () => onSelectStation?.(st.id) }}
          >
            <Popup>
              <strong>{st.name}</strong><br />
              {st.operator ? `${st.operator} · ` : ''}{st.district}, {st.state}<br />
              {st.charger_type}{st.power_kw ? ` (${st.power_kw} kW)` : ''} · {st.standards.join(', ') || 'Standard N/A'}<br />
              {fmt(st.distance_along_route_km)} km from start · {fmt(st.detour_km)} km detour<br />
              <small>{st.status}</small>
            </Popup>
          </CircleMarker>
        )
      })}

      {selectedRoute?.stops.map((stop) => (
        <Marker
          key={`stop-${stop.id}`}
          position={[stop.latitude, stop.longitude]}
          icon={stopNumberIcon(stop.stop_order)}
          eventHandlers={{ click: () => onSelectStation?.(stop.id) }}
        >
          <Popup>
            <strong>Stop {stop.stop_order}: {stop.name}</strong><br />
            {stop.operator ? `${stop.operator} · ` : ''}{stop.charger_type}{stop.power_kw ? ` · ${stop.power_kw} kW` : ''}<br />
            {fmt(stop.distance_along_route_km)} km from start ({fmt(stop.detour_km)} km detour)<br />
            Arrive {fmt(stop.arrival_soc_pct, 0)}% → Charge {Math.round(stop.charge_minutes)} min → Depart {fmt(stop.target_departure_soc_pct, 0)}%<br />
            <small>{stop.standards.join(', ') || 'Connector N/A'} · {stop.total_chargers} charger(s)</small>
          </Popup>
        </Marker>
      ))}

      <Marker position={[origin.lat, origin.lon]} icon={endpointIcon('A', '#14563e')}>
        <Popup><strong>Origin:</strong> {origin.name}</Popup>
      </Marker>
      <Marker position={[destination.lat, destination.lon]} icon={endpointIcon('B', '#b91c1c')}>
        <Popup><strong>Destination:</strong> {destination.name}</Popup>
      </Marker>
    </MapContainer>
  )
}
