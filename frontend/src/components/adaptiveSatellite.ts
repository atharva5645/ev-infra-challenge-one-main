import type maplibregl from 'maplibre-gl'

const SERVICE = 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer'
const BLOCK = 8
const availability = new Map<string, Promise<number[] | null>>()
let protocolRegistered = false

async function tileAvailable(z: number, x: number, y: number): Promise<boolean> {
  const left = Math.floor(x / BLOCK) * BLOCK
  const top = Math.floor(y / BLOCK) * BLOCK
  const key = `${z}/${top}/${left}`
  if (!availability.has(key)) {
    availability.set(key, fetch(`${SERVICE}/tilemap/${z}/${top}/${left}/${BLOCK}/${BLOCK}?f=json`)
      .then(async (response) => {
        if (!response.ok) throw new Error(`Imagery availability ${response.status}`)
        const body = await response.json() as { valid?: boolean; data?: number[] }
        return body.valid && Array.isArray(body.data) ? body.data : null
      }).catch(() => null))
    if (availability.size > 512) availability.delete(availability.keys().next().value as string)
  }
  const data = await availability.get(key)
  // If the tilemap service is temporarily unavailable, prefer imagery over a blank map.
  return data === null || data === undefined ? z <= 17 : data[(y - top) * BLOCK + x - left] === 1
}

export async function findAvailableSatelliteTile(z: number, x: number, y: number): Promise<{ zoom: number; x: number; y: number }> {
  for (let sourceZoom = z; sourceZoom >= 0; sourceZoom--) {
    const factor = 2 ** (z - sourceZoom)
    const sourceX = Math.floor(x / factor)
    const sourceY = Math.floor(y / factor)
    if (!await tileAvailable(sourceZoom, sourceX, sourceY)) continue
    return { zoom: sourceZoom, x: sourceX, y: sourceY }
  }
  throw new Error('No satellite imagery is available for this location')
}

export async function loadAdaptiveSatelliteTile(z: number, x: number, y: number, signal?: AbortSignal): Promise<ImageBitmap> {
  let source = await findAvailableSatelliteTile(z, x, y)
  for (; source.zoom >= 0; source = { zoom: source.zoom - 1, x: Math.floor(source.x / 2), y: Math.floor(source.y / 2) }) {
    if (signal?.aborted) throw new DOMException('Tile request cancelled', 'AbortError')
    const { zoom: sourceZoom, x: sourceX, y: sourceY } = source
    const factor = 2 ** (z - sourceZoom)
    if (sourceZoom < z && !await tileAvailable(sourceZoom, sourceX, sourceY)) continue
    let image: ImageBitmap
    try {
      const response = await fetch(`${SERVICE}/tile/${sourceZoom}/${sourceY}/${sourceX}`, { signal })
      if (!response.ok) continue
      image = await createImageBitmap(await response.blob())
    } catch (reason) {
      if (signal?.aborted) throw reason
      continue
    }
    if (sourceZoom === z) return image
    const canvas = document.createElement('canvas')
    canvas.width = canvas.height = 256
    const context = canvas.getContext('2d')
    if (!context) throw new Error('Satellite canvas is unavailable')
    const tileWidth = image.width / factor
    const tileHeight = image.height / factor
    context.imageSmoothingEnabled = true
    context.imageSmoothingQuality = 'high'
    context.drawImage(image, (x % factor) * tileWidth, (y % factor) * tileHeight,
      tileWidth, tileHeight, 0, 0, 256, 256)
    image.close()
    return createImageBitmap(canvas)
  }
  throw new Error('No satellite imagery is available for this location')
}

export function registerAdaptiveSatelliteProtocol(maplibre: typeof maplibregl): void {
  if (protocolRegistered) return
  maplibre.addProtocol('ev-esri', async (params, controller) => {
    const match = /^ev-esri:\/\/(\d+)\/(\d+)\/(\d+)$/.exec(params.url)
    if (!match) throw new Error('Invalid satellite tile URL')
    const image = await loadAdaptiveSatelliteTile(Number(match[1]), Number(match[2]), Number(match[3]), controller.signal)
    return { data: image }
  })
  protocolRegistered = true
}
