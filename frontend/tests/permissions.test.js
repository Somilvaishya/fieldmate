/**
 * What the phone has said yes or no to, read honestly.
 *
 * The thing worth pinning is the limit: a permission that is off stays off - nothing here may claim
 * to turn it back on - and every function answers rather than throws, because a screen that threw
 * over "I don't know" would be worse than one that said so.
 */
import { describe, it, expect, afterEach, vi } from 'vitest'
import { status, statuses, ask, problems, KINDS } from '../src/lib/permissions'

function phone({ perms = {}, notification, geolocation = true, camera = true } = {}) {
  vi.stubGlobal('navigator', {
    permissions: { query: async ({ name }) => ({ state: perms[name] ?? 'prompt' }) },
    geolocation: geolocation ? { getCurrentPosition: vi.fn() } : undefined,
    mediaDevices: camera ? { getUserMedia: vi.fn() } : undefined,
  })
  if (notification === undefined) vi.stubGlobal('Notification', undefined)
  else vi.stubGlobal('Notification', { permission: notification, requestPermission: vi.fn() })
}

afterEach(() => vi.unstubAllGlobals())

describe('reading a permission', () => {
  it('maps granted, prompt and denied to on, not asked and off', async () => {
    phone({ perms: { geolocation: 'granted', camera: 'denied' } })
    expect(await status('location')).toBe('on')
    expect(await status('camera')).toBe('off')
    phone({ perms: { geolocation: 'prompt' } })
    expect(await status('location')).toBe('not_asked')
  })

  it('reads notifications off Notification, where "default" means not asked', async () => {
    phone({ notification: 'default' })
    expect(await status('notifications')).toBe('not_asked')
    phone({ notification: 'granted' })
    expect(await status('notifications')).toBe('on')
    phone({ notification: 'denied' })
    expect(await status('notifications')).toBe('off')
  })

  it('says unsupported where the browser has no such thing', async () => {
    phone({ geolocation: false, camera: false })
    expect(await status('location')).toBe('unsupported')
    expect(await status('camera')).toBe('unsupported')
    expect(await status('notifications')).toBe('unsupported')
  })

  it('treats a browser that cannot be asked as not asked, never as off', async () => {
    // Off would tell somebody to go and change a setting nobody has touched.
    vi.stubGlobal('navigator', { geolocation: {}, mediaDevices: { getUserMedia() {} } })
    expect(await status('location')).toBe('not_asked')
  })

  it('does not throw when the query itself fails', async () => {
    vi.stubGlobal('navigator', {
      permissions: { query: async () => { throw new TypeError('camera is not a valid name') } },
      geolocation: {}, mediaDevices: { getUserMedia() {} },
    })
    expect(await status('camera')).toBe('not_asked')
  })

  it('answers all three at once', async () => {
    phone({ perms: { geolocation: 'granted', camera: 'prompt' }, notification: 'denied' })
    expect(await statuses()).toEqual({ location: 'on', camera: 'not_asked', notifications: 'off' })
    expect(KINDS).toEqual(['location', 'camera', 'notifications'])
  })
})

describe('asking', () => {
  it('shows the phone its own box for location and reads the answer back', async () => {
    phone({ perms: { geolocation: 'prompt' } })
    navigator.geolocation.getCurrentPosition = (ok) => {
      navigator.permissions.query = async () => ({ state: 'granted' })
      ok({})
    }
    expect(await ask('location')).toBe('on')
  })

  it('reports off when the person said no, even where the browser cannot be queried', async () => {
    vi.stubGlobal('navigator', {
      geolocation: { getCurrentPosition: (_ok, fail) => fail({ code: 1 }) },
      mediaDevices: { getUserMedia() {} },
    })
    expect(await ask('location')).toBe('off')
  })

  it('opens the camera only to raise the question, and lets go of it straight away', async () => {
    const stop = vi.fn()
    phone({ perms: { camera: 'prompt' } })
    navigator.mediaDevices.getUserMedia = async () => {
      navigator.permissions.query = async () => ({ state: 'granted' })
      return { getTracks: () => [{ stop }, { stop }] }
    }
    expect(await ask('camera')).toBe('on')
    expect(stop).toHaveBeenCalledTimes(2)
  })

  it('a camera refusal is off', async () => {
    phone({ perms: { camera: 'prompt' } })
    navigator.mediaDevices.getUserMedia = async () => {
      const e = new Error('no')
      e.name = 'NotAllowedError'
      throw e
    }
    expect(await ask('camera')).toBe('off')
  })

  it('a location that was allowed but had no fix in time is not a refusal', async () => {
    phone({ perms: { geolocation: 'granted' } })
    navigator.geolocation.getCurrentPosition = (_ok, fail) => fail({ code: 3 })
    expect(await ask('location')).toBe('on')
  })

  it('asks for notifications through the Notification API', async () => {
    phone({ notification: 'default' })
    Notification.requestPermission = vi.fn(async () => { Notification.permission = 'granted' })
    expect(await ask('notifications')).toBe('on')
    expect(Notification.requestPermission).toHaveBeenCalled()
  })
})

describe('what the app cannot work without', () => {
  it('names location and camera when off or not asked, and never notifications', () => {
    expect(problems({ location: 'off', camera: 'on', notifications: 'off' })).toEqual(['location'])
    expect(problems({ location: 'on', camera: 'not_asked', notifications: 'on' })).toEqual(['camera'])
    expect(problems({ location: 'off', camera: 'off', notifications: 'on' }))
      .toEqual(['location', 'camera'])
  })

  it('says nothing when both are on, or when the browser cannot tell', () => {
    expect(problems({ location: 'on', camera: 'on', notifications: 'off' })).toEqual([])
    expect(problems({ location: 'unsupported', camera: 'unsupported' })).toEqual([])
    expect(problems({})).toEqual([])
  })
})
