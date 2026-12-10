import { describe, expect, it } from 'vitest'
import { likelyDuplicate, metresBetween } from '../src/lib/nearby'
import { drawStamp } from '../src/lib/image'

const HERE = { latitude: 28.6139, longitude: 77.209 }

describe('a shop that may already exist', () => {
  const shops = [
    { name: 'FM-OUT-1', outlet_name: 'Laxmi General Store', mobile_no: '9811111111',
      latitude: 28.61392, longitude: 77.20902 },
    { name: 'FM-OUT-2', outlet_name: 'Sharma Kirana', mobile_no: '9822222222',
      latitude: 28.7, longitude: 77.3 },
  ]

  it('is the same shop when the mobile number matches, wherever the pin is', () => {
    const found = likelyDuplicate(shops, { outlet_name: 'New', mobile_no: '9822222222', ...HERE })
    expect(found.shop.name).toBe('FM-OUT-2')
    expect(found.reason).toBe('mobile')
  })

  it('is very likely the same shop with a similar name a few metres away', () => {
    const found = likelyDuplicate(shops, { outlet_name: 'Laxmi General Store ', mobile_no: '9800000000', ...HERE })
    expect(found.shop.name).toBe('FM-OUT-1')
    expect(found.reason).toBe('near')
    expect(found.metres).toBeLessThanOrEqual(30)
  })

  it('is a different shop with a different name next door', () => {
    expect(likelyDuplicate(shops, { outlet_name: 'Gupta Medical', mobile_no: '9800000000', ...HERE })).toBeNull()
  })

  it('says nothing about a name match with no pin to compare', () => {
    expect(likelyDuplicate(shops, { outlet_name: 'Laxmi General Store', mobile_no: '' })).toBeNull()
  })

  it('measures a short walk in metres', () => {
    const m = metresBetween(HERE, { latitude: 28.6148, longitude: 77.209 })
    expect(m).toBeGreaterThan(95)
    expect(m).toBeLessThan(105)
  })
})

describe('the location stamped onto a shop photo', () => {
  function fakeContext() {
    const calls = []
    return {
      calls,
      fillRect: (...a) => calls.push(['rect', ...a]),
      fillText: (text) => calls.push(['text', text]),
      set fillStyle(v) {}, set font(v) {}, set textBaseline(v) {},
    }
  }

  it('writes every line onto a band across the bottom', () => {
    const ctx = fakeContext()
    const band = drawStamp(ctx, 1280, 960, ['28.6139, 77.209  ±8 m', '10 Dec 2026, 11:42', 'Ravi'])
    expect(band).toBeGreaterThan(0)
    const rect = ctx.calls.find((c) => c[0] === 'rect')
    expect(rect[2] + rect[4]).toBe(960)
    expect(ctx.calls.filter((c) => c[0] === 'text').map((c) => c[1]))
      .toEqual(['28.6139, 77.209  ±8 m', '10 Dec 2026, 11:42', 'Ravi'])
  })

  it('draws nothing when there is nothing to say', () => {
    const ctx = fakeContext()
    expect(drawStamp(ctx, 100, 100, [null, ''])).toBe(0)
    expect(ctx.calls).toEqual([])
  })
})

import { movedFar } from '../src/sync/pinger'

describe('when the phone tells the server it has moved', () => {
  const sent = { lat: 28.6139, lon: 77.209 }
  it('waits while the rep stands in a shop', () => {
    expect(movedFar(sent, { latitude: 28.61395, longitude: 77.20905 })).toBe(false)
  })
  it('goes now once the rep has ridden on', () => {
    expect(movedFar(sent, { latitude: 28.6148, longitude: 77.209 })).toBe(true)
  })
  it('has nothing to compare before the first upload', () => {
    expect(movedFar(null, { latitude: 28.6, longitude: 77.2 })).toBe(false)
  })
})
