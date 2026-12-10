import { test } from 'node:test'
import assert from 'node:assert/strict'
import { findAvailableSatelliteTile } from './adaptiveSatellite.ts'

test('uses the nearest available ancestor instead of an unavailable close-zoom tile', async () => {
  const requests = []
  const originalFetch = globalThis.fetch
  globalThis.fetch = async (url) => {
    requests.push(String(url))
    const zoom = Number(String(url).match(/tilemap\/(\d+)\//)?.[1])
    return { ok: true, json: async () => ({ valid: true, data: Array(64).fill(zoom <= 18 ? 1 : 0) }) }
  }
  try {
    const tile = await findAvailableSatelliteTile(19, 374283, 209436)
    assert.deepEqual(tile, { zoom: 18, x: 187141, y: 104718 })
    assert.equal(requests.length, 2)
    assert.match(requests[0], /tilemap\/19\/209432\/374280\/8\/8/)
  } finally {
    globalThis.fetch = originalFetch
  }
})
