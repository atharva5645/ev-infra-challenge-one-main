import { useRef, useState } from 'react'
import { TileLayer } from 'react-leaflet'

type TileProvider = {
  url: string
  attribution: string
  subdomains?: string | string[]
  maxNativeZoom: number
}

const TILE_PROVIDERS: TileProvider[] = [
  {
    url: 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}',
    attribution: 'Tiles &copy; Esri',
    maxNativeZoom: 13,
  },
  {
    url: 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/{z}/{y}/{x}',
    attribution: 'Tiles &copy; Esri',
    maxNativeZoom: 13,
  },
  {
    url: 'https://tile.openstreetmap.org/{z}/{x}/{y}.png',
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    maxNativeZoom: 19,
  },
]

const ERRORS_BEFORE_FALLBACK = 3

/**
 * TileLayer with automatic multi-provider fallback when a tile server is
 * unreachable or rate-limited.
 */
export default function ResilientTileLayer({
  onTilesStatusChange,
  preferOpenStreetMap = false,
}: {
  onTilesStatusChange?: (unavailable: boolean) => void
  preferOpenStreetMap?: boolean
}) {
  const [providerIndex, setProviderIndex] = useState(0)
  const errorCountRef = useRef(0)
  const providers = preferOpenStreetMap
    ? [TILE_PROVIDERS[2], TILE_PROVIDERS[0], TILE_PROVIDERS[1]]
    : TILE_PROVIDERS
  const provider = providers[providerIndex]

  return (
    <TileLayer
      key={provider.url}
      url={provider.url}
      attribution={provider.attribution}
      maxNativeZoom={provider.maxNativeZoom}
      maxZoom={19}
      {...(provider.subdomains ? { subdomains: provider.subdomains } : {})}
      eventHandlers={{
        tileload: () => {
          errorCountRef.current = 0
          onTilesStatusChange?.(false)
        },
        tileerror: () => {
          errorCountRef.current += 1
          if (errorCountRef.current < ERRORS_BEFORE_FALLBACK) return

          if (providerIndex < providers.length - 1) {
            errorCountRef.current = 0
            setProviderIndex((idx) => idx + 1)
          } else {
            onTilesStatusChange?.(true)
          }
        },
      }}
    />
  )
}
