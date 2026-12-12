/**
 * Live tracking on the phone: which fixes are kept while moving, and how uploads behave when the
 * server is slow, paused or changing its mind.
 *
 * Found on kgopldummy, 12 Dec 2026: a rep on a bike left five fixes in fourteen minutes, each
 * 300 m from the last, so the manager's map drew straight chords across the blocks between them.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'

const uploadPings = vi.fn(async () => ({ ok: true }))
vi.mock('../src/lib/geo', () => ({ tryPosition: vi.fn(async () => null) }))
vi.mock('../src/api/client', () => ({
  api: { uploadPings: (...a) => uploadPings(...a) },
  ApiError: class ApiError extends Error {},
}))

const pinger = await import('../src/sync/pinger')
const { db } = await import('../src/db')

// ~111 m per 0.001 degree of latitude.
const at = (seconds, north = 0, acc = 8) => ({ lat: 28.6 + north, lon: 77.2, acc, at: seconds * 1000 })
const cfg = { fixSeconds: 10, fixMetres: 25, pingSeconds: 90 }

describe('which fixes a moving phone keeps', () => {
  it('keeps the first one', () => {
    expect(pinger.shouldKeep(null, at(0), cfg)).toBe(true)
  })

  it('keeps one every 25 m once 10 s have passed - a bike gets a point every block', () => {
    expect(pinger.shouldKeep(at(0), at(10, 0.0005), cfg)).toBe(true) // ~55 m
  })

  it('does not keep a rep standing at a counter', () => {
    expect(pinger.shouldKeep(at(0), at(30, 0.00005), cfg)).toBe(false) // ~5 m
  })

  it('never floods the trail, however fast the bike', () => {
    expect(pinger.shouldKeep(at(0), at(4, 0.001), cfg)).toBe(false)
  })

  it('takes a corner early, because a straight line is exactly what gets a corner wrong', () => {
    const heading_north = { ...at(0), hdg: 0 }
    const turned_east = { lat: 28.6, lon: 77.2003, acc: 8, at: 5000 } // ~30 m due east, 5 s on
    expect(pinger.shouldKeep(heading_north, turned_east, cfg)).toBe(true)
    const straight_on = { ...at(5, 0.0003) }
    expect(pinger.shouldKeep(heading_north, straight_on, cfg)).toBe(false)
  })

  it('does not count a move inside the fix\'s own uncertainty', () => {
    expect(pinger.shouldKeep(at(0), at(20, 0.0003, 60), cfg)).toBe(false) // 33 m, good to 60
  })

  it('still sends a heartbeat when nothing moves', () => {
    expect(pinger.shouldKeep(at(0), at(91, 0), cfg)).toBe(true)
  })

  it('reads a bearing the way a compass does', () => {
    expect(Math.round(pinger.bearing({ lat: 28.6, lon: 77.2 }, { lat: 28.61, lon: 77.2 }))).toBe(0)
    expect(Math.round(pinger.bearing({ lat: 28.6, lon: 77.2 }, { lat: 28.6, lon: 77.21 }))).toBe(90)
  })
})

async function queue(n) {
  await db.pings.bulkAdd(Array.from({ length: n }, (_, i) => ({
    t: `2026-12-12 06:${String(Math.floor(i / 60) % 60).padStart(2, '0')}:${String(i % 60).padStart(2, '0')}`,
    lat: 28.6, lon: 77.2, acc: 8, mock: 0, sent: 0,
  })))
}

describe('sending', () => {
  beforeEach(async () => {
    pinger.stop()
    await db.pings.clear()
    uploadPings.mockReset()
    uploadPings.mockImplementation(async () => ({ ok: true }))
    pinger.configure({ live_tracking: true, pause_location_uploads: false })
  })

  it('sends a long offline stretch in pieces the server accepts', async () => {
    await queue(1200)
    const result = await pinger.flush()
    expect(uploadPings).toHaveBeenCalledTimes(3)
    expect(Math.max(...uploadPings.mock.calls.map((c) => c[1].length))).toBeLessThanOrEqual(500)
    expect(result.sent).toBe(1200)
    expect(await db.pings.count()).toBe(0)
  })

  it('keeps every fix while uploads are paused, and stops asking until told', async () => {
    await queue(10)
    uploadPings.mockImplementation(async () => ({
      held: true, retry_after_s: 300, tracking: { pause_location_uploads: true },
    }))
    const result = await pinger.flush()
    expect(result.held).toBe(10)
    expect(await db.pings.count()).toBe(10)
    expect(pinger.trackingState().live.paused).toBe(true)
    // Asked again straight away: refused on the phone, the server is left alone.
    expect((await pinger.flush()).skipped).toBe('backoff')
    expect(uploadPings).toHaveBeenCalledTimes(1)
    // The admin un-pauses; the next answer of any kind carries it, and the wait is over.
    pinger.configure({ pause_location_uploads: false })
    uploadPings.mockImplementation(async () => ({ ok: true }))
    expect((await pinger.flush()).sent).toBe(10)
  })

  it('adopts new settings from the answer to an upload', async () => {
    await queue(1)
    uploadPings.mockImplementation(async () => ({
      tracking: { live_upload_seconds: 120, live_fix_seconds: 20, live_fix_metres: 40, live_tracking: true },
    }))
    await pinger.flush()
    const live = pinger.trackingState().live
    expect([live.uploadSeconds, live.fixSeconds, live.fixMetres]).toEqual([120, 20, 40])
  })

  it('backs off a failing server instead of hammering it, and keeps the fixes', async () => {
    await queue(3)
    uploadPings.mockImplementation(async () => { throw new Error('502') })
    expect((await pinger.flush()).error).toBe('502')
    expect((await pinger.flush()).skipped).toBe('backoff')
    expect(uploadPings).toHaveBeenCalledTimes(1)
    expect(await db.pings.count()).toBe(3)
  })

  it('never runs two uploads of the same fixes at once', async () => {
    await queue(5)
    // Paused-to-unpaused above may have left a backoff; clear it the way the admin would.
    pinger.configure({ pause_location_uploads: true })
    pinger.configure({ pause_location_uploads: false })
    let release
    uploadPings.mockImplementation(() => new Promise((r) => { release = () => r({ ok: true }) }))
    const a = pinger.flush()
    const b = pinger.flush()
    await new Promise((r) => setTimeout(r, 0))
    release()
    await Promise.all([a, b])
    expect(uploadPings).toHaveBeenCalledTimes(1)
  })
})
