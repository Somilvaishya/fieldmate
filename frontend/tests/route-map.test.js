import { describe, it, expect } from 'vitest'
import { nextStop } from '../src/lib/nearby'
import { shopState, shopSvg, SHOP_COLOURS } from '../src/lib/mapIcons'

const shops = [
  { name: 'A', outlet_name: 'Alpha', sequence: 1, latitude: 28.6000, longitude: 77.2000 },
  { name: 'B', outlet_name: 'Bravo', sequence: 2, latitude: 28.6100, longitude: 77.2000 },
  { name: 'C', outlet_name: 'Charlie', sequence: 3, latitude: 0, longitude: 0 },
]

describe('nextStop', () => {
  it('picks the nearest unvisited pinned shop when the rep is located', () => {
    const here = { latitude: 28.6095, longitude: 77.2 }
    const got = nextStop(shops, new Set(), here)
    expect(got.shop.name).toBe('B')
    expect(got.metres).toBeLessThan(100)
  })

  it('skips visited shops', () => {
    const here = { latitude: 28.6095, longitude: 77.2 }
    expect(nextStop(shops, new Set(['B']), here).shop.name).toBe('A')
  })

  it('falls back to route order with no position', () => {
    const got = nextStop(shops, new Set(['A']), null)
    expect(got).toEqual({ shop: shops[1], metres: null })
  })

  it('falls back to route order when only unpinned shops are left', () => {
    const got = nextStop(shops, new Set(['A', 'B']), { latitude: 28.6, longitude: 77.2 })
    expect(got.shop.name).toBe('C')
    expect(got.metres).toBeNull()
  })

  it('is null once every shop is done', () => {
    expect(nextStop(shops, new Set(['A', 'B', 'C']), null)).toBeNull()
    expect(nextStop([], new Set(), null)).toBeNull()
  })
})

describe('shopState', () => {
  it('orders visited over next over pending', () => {
    const pending = { name: 'P', approval_status: 'Pending Approval' }
    expect(shopState(pending, new Set(['P']), 'P')).toBe('visited')
    expect(shopState(pending, new Set(), 'P')).toBe('next')
    expect(shopState(pending, new Set(), 'X')).toBe('pending')
    expect(shopState({ name: 'Q', approval_status: 'Approved' }, new Set(), 'X')).toBe('todo')
    expect(shopState({ name: 'Q' }, new Set(), 'X')).toBe('todo')
  })

  it('has a colour for every state', () => {
    for (const s of ['visited', 'next', 'pending', 'todo']) expect(SHOP_COLOURS[s]).toMatch(/^#/)
  })
})

describe('marker svg', () => {
  it('puts the route number on the shop pin', () => {
    expect(shopSvg('#123456', '7')).toContain('>7</text>')
    expect(shopSvg('#123456')).not.toContain('<text')
  })
})

import { roadRoute, straightRoute, etaParts, midpoint, needsReroute } from '../src/lib/routing'
import { destinationSvg, headingBetween, turnTowards } from '../src/lib/mapIcons'

const from = { latitude: 28.6, longitude: 77.2 }
const to = { latitude: 28.61, longitude: 77.2 }

describe('road route', () => {
  it('reads the road, distance and time from OSRM', async () => {
    const fetchImpl = async (url) => {
      expect(url).toContain('/77.2,28.6;77.2,28.61?overview=full&geometries=geojson')
      return { ok: true, json: async () => ({ code: 'Ok', routes: [{ distance: 1450.4, duration: 301.6,
        geometry: { coordinates: [[77.2, 28.6], [77.21, 28.605], [77.2, 28.61]] } }] }) }
    }
    const r = await roadRoute(from, to, { fetchImpl })
    expect(r).toEqual({ points: [[28.6, 77.2], [28.605, 77.21], [28.61, 77.2]],
                        metres: 1450, seconds: 302, road: true })
  })

  it('falls back to a straight estimate when the router fails or finds nothing', async () => {
    const down = async () => { throw new Error('offline') }
    const refused = async () => ({ ok: false, status: 429 })
    const noRoute = async () => ({ ok: true, json: async () => ({ code: 'NoRoute', routes: [] }) })
    for (const fetchImpl of [down, refused, noRoute]) {
      const r = await roadRoute(from, to, { fetchImpl })
      expect(r.road).toBe(false)
      expect(r.points).toEqual([[28.6, 77.2], [28.61, 77.2]])
    }
  })

  it('estimates the straight line with a detour and bike speed', () => {
    const r = straightRoute(from, to)
    // ~1112 m as the crow flies, x1.3 on the road, at 18 km/h.
    expect(r.metres).toBeGreaterThan(1400)
    expect(r.metres).toBeLessThan(1500)
    expect(r.seconds).toBe(Math.round(r.metres / 5))
  })
})

describe('eta and line helpers', () => {
  it('rounds to whole minutes, never zero, and splits hours', () => {
    expect(etaParts(10)).toEqual({ hours: 0, minutes: 1, total: 1 })
    expect(etaParts(720)).toEqual({ hours: 0, minutes: 12, total: 12 })
    expect(etaParts(3900)).toEqual({ hours: 1, minutes: 5, total: 65 })
  })

  it('finds the halfway point by distance, not by vertex count', () => {
    const [lat, lng] = midpoint([[0, 0], [0, 0.001], [0, 0.002], [0, 0.01]])
    expect(lat).toBe(0)
    expect(lng).toBeCloseTo(0.005, 4)
    expect(midpoint([])).toBeNull()
  })

  it('reroutes only after a real distance', () => {
    expect(needsReroute(null, from)).toBe(true)
    expect(needsReroute(from, { latitude: 28.6003, longitude: 77.2 })).toBe(false)
    expect(needsReroute(from, { latitude: 28.601, longitude: 77.2 })).toBe(true)
  })
})

describe('rider and destination markers', () => {
  it('colours the next-stop pin', () => {
    expect(destinationSvg('#123')).toContain('#123')
  })

  it('turns the rider with the direction of travel, ignoring jitter', () => {
    expect(Math.round(headingBetween(from, { latitude: 28.6, longitude: 77.199 }))).toBe(270)
    expect(Math.round(headingBetween(from, { latitude: 28.6, longitude: 77.201 }, 270))).toBe(90)
    expect(Math.round(headingBetween(from, { latitude: 28.601, longitude: 77.2 }))).toBe(0)
    // A couple of metres at a standstill: keep facing the way they came.
    expect(headingBetween(from, { latitude: 28.6, longitude: 77.20001 }, 123)).toBe(123)
    expect(headingBetween(null, from, 45)).toBe(45)
  })

  it('turns the short way round', () => {
    expect(turnTowards(350, 10)).toBe(370)
    expect(turnTowards(10, 350)).toBe(-10)
    expect(turnTowards(null, 90)).toBe(90)
  })
})

import { shopSvg as pinSvg, riderHtml } from '../src/lib/mapIcons'

describe('route map design markers', () => {
  it('writes the route number in white on the coloured pin', () => {
    const svg = pinSvg('#006c49', '3')
    expect(svg).toContain('fill="#006c49"')
    expect(svg).toMatch(/fill="#fff"[^>]*>3<\/text>/)
  })

  it('draws the rider from above, turned to its heading, with no picture background', () => {
    const html = riderHtml(135)
    expect(html).toContain('rotate(135deg)')
    expect(html).toContain('<svg')
    expect(html).not.toContain('<img')
  })
})
