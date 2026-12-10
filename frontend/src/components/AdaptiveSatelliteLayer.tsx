import { useEffect } from 'react'
import L from 'leaflet'
import { useMap } from 'react-leaflet'
import { loadAdaptiveSatelliteTile } from './adaptiveSatellite'

class SatelliteGridLayer extends L.GridLayer {
  createTile(coords: L.Coords, done: L.DoneCallback): HTMLElement {
    const canvas = document.createElement('canvas')
    canvas.width = canvas.height = 256
    void loadAdaptiveSatelliteTile(coords.z, coords.x, coords.y).then((image) => {
      const context = canvas.getContext('2d')
      if (!context) throw new Error('Satellite canvas is unavailable')
      context.drawImage(image, 0, 0, 256, 256)
      image.close()
      done(undefined, canvas)
    }).catch((reason: Error) => done(reason, canvas))
    return canvas
  }
}

export default function AdaptiveSatelliteLayer({ onTilesStatusChange }: { onTilesStatusChange?: (unavailable: boolean) => void }) {
  const map = useMap()
  useEffect(() => {
    const layer = new SatelliteGridLayer({ maxZoom: 19,
      attribution: 'Imagery &copy; Esri, Vantor, Earthstar Geographics, and the GIS User Community' })
    layer.on('tileload', () => onTilesStatusChange?.(false))
    layer.on('tileerror', () => onTilesStatusChange?.(true))
    layer.addTo(map)
    return () => { layer.remove() }
  }, [map, onTilesStatusChange])
  return null
}
