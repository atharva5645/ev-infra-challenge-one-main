import { useEffect, useRef, useState } from 'react'
import { TileLayer } from 'react-leaflet'

type TileProvider = {
  url: string
  attribution: string
  subdomains?: string | string[]
  maxNativeZoom: number
}

const TILE_PROVIDERS: TileProvider[] = [
  {
    url: 'https://tile.openstreetmap.org/{z}/{x}/{y}.png',
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    maxNativeZoom: 19,
  },
  {
    url: 'https://{s}.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}.png',
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors &copy; CARTO',
    subdomains: 'abcd',
    maxNativeZoom: 20,
  },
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
  const providers = preferOpenStreetMap ? TILE_PROVIDERS.slice(0, 2) : TILE_PROVIDERS
  const activeIndex = Math.min(providerIndex, providers.length - 1)
  const provider = providers[activeIndex]

  useEffect(() => {
    errorCountRef.current = 0
    setProviderIndex(0)
  }, [preferOpenStreetMap])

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

          if (activeIndex < providers.length - 1) {
            errorCountRef.current = 0
            setProviderIndex((idx) => Math.min(idx + 1, providers.length - 1))
          } else {
            onTilesStatusChange?.(true)
          }
        },
      }}
    />
  )
}
