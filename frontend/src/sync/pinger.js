import { db, deviceUuid, getMeta, setMeta } from '../db'
import { api, ApiError } from '../api/client'
import { tryPosition } from '../lib/geo'
import { metresBetween } from '../lib/nearby'

// Defaults; overridden by whatever bootstrap returned from FieldMate Settings.
let PING_SECONDS = 90
let UPLOAD_EVERY = 5 * 60 * 1000

// A move this far from the last fix the server has goes up straight away (still no more than
// once a minute - see MIN_GAP). Standing in a shop, the batch waits; riding between shops, the
// manager's live map follows within a ping or two, the way a delivery app's rider marker does.
export const MOVED_M = 50
let lastSent = null

// Whether this company tracks the trail at all. Default on, because that is the DocType's
// default and because a phone that has not reached bootstrap yet must not quietly stop
// recording a day somebody is already working.
let TRACKING = true

// Never two uploads inside this window, whoever asks for one. Check-in, check-out and the
// app coming back to the foreground all land within seconds of each other, and each upload
// is a radio wake-up - which is the expensive part, not the fixes.
const MIN_GAP = 60 * 1000

let pingTimer = null
let uploadTimer = null
let lastFlushAt = 0

export function configure(settings = {}) {
  if (settings.gps_ping_interval_seconds) PING_SECONDS = settings.gps_ping_interval_seconds
  // Only an explicit `false` turns it off. An absent key is a bootstrap that predates the
  // setting, not a company that opted out.
  if (settings.track_gps_trail === false) {
    TRACKING = false
    // It may already be running: the day resumed on a cached bootstrap and the live one
    // arrived a moment later saying not to.
    if (isRunning()) stop()
  } else if (settings.track_gps_trail === true) {
    TRACKING = true
  }
}

export function isTracking() {
  return TRACKING
}

/** Record one fix. Cheap, silent, and never interrupts what the rep is doing. */
async function collect() {
  const pos = await tryPosition()
  if (!pos) return false
  await db.pings.add({
    t: new Date().toISOString().slice(0, 19).replace('T', ' '),
    lat: pos.latitude,
    lon: pos.longitude,
    acc: pos.accuracy_m,
    mock: pos.is_mock_location ? 1 : 0,
    sent: 0,
  })
  if (movedFar(lastSent, pos)) flushSoon().catch(() => {})
  return true
}

/** Has the phone gone far enough from what the server last heard to tell it now? */
export function movedFar(sent, pos, metres = MOVED_M) {
  if (!sent || !pos) return false
  return metresBetween(
    { latitude: sent.lat, longitude: sent.lon },
    { latitude: pos.latitude, longitude: pos.longitude },
  ) > metres
}

/** Send what has accumulated.
 *
 * Batched rather than sent per fix: a radio wake-up every 90 seconds costs far more battery
 * than the fixes themselves, and the budget is under 20% over a nine hour day.
 */
export async function flush() {
  lastFlushAt = Date.now()
  if (!navigator.onLine) return { skipped: 'offline' }

  const pending = await db.pings.where('sent').equals(0).toArray()
  if (!pending.length) return { sent: 0 }

  try {
    const device = await deviceUuid()
    const result = await api.uploadPings(device, pending.map(({ t, lat, lon, acc, mock }) => ({
      t, lat, lon, acc, mock: !!mock,
    })))
    // Delete rather than mark: the server now holds them, and the phone has no reason to.
    await db.pings.bulkDelete(pending.map((p) => p.id))
    const newest = pending[pending.length - 1]
    lastSent = { lat: newest.lat, lon: newest.lon }
    await setMeta('lastPingUploadAt', Date.now())
    return { sent: pending.length, ...result }
  } catch (e) {
    // Keep them. An offline morning uploads in one go when signal returns.
    if (e instanceof ApiError && ['OFFLINE', 'AUTH_REQUIRED'].includes(e.code)) {
      return { sent: 0, kept: pending.length }
    }
    return { sent: 0, error: e.message }
  }
}

/** Flush unless one just went out.
 *
 * This is what the moments that matter call - the day starting, a check-in, a check-out,
 * signal coming back, the app returning to the foreground. Without it the trail first
 * appeared on the desk ten minutes after the rep had walked into the shop, which read as
 * the device not pinging at all.
 */
export async function flushSoon({ force = false } = {}) {
  if (!force && Date.now() - lastFlushAt < MIN_GAP) return { skipped: 'too soon' }
  return flush()
}

export async function pendingPings() {
  return db.pings.where('sent').equals(0).count()
}

// Signal returning and the app being reopened are both moments where the desk is most
// likely to be looking and the phone is most likely to be holding a backlog.
function onWake() {
  if (document.visibilityState === 'hidden') return
  flushSoon().catch(() => {})
}

export function start() {
  stop()
  // Switched off: no fixes are taken, so there is nothing to upload and nothing to drain the
  // battery for. The server measures the day along the route visited instead - day start, then
  // each shop - so travel and the expense claim it is paid against still have a figure.
  if (!TRACKING) return
  // The first fix goes up on its own rather than waiting out the batch window. One small
  // request at the start of a day, or when the app is reopened, against a budget measured
  // over nine hours.
  collect().then((got) => {
    if (got) flushSoon({ force: true }).catch(() => {})
  }).catch(() => {})
  pingTimer = setInterval(collect, PING_SECONDS * 1000)
  uploadTimer = setInterval(flush, UPLOAD_EVERY)
  window.addEventListener('online', onWake)
  document.addEventListener('visibilitychange', onWake)
}

export function stop() {
  clearInterval(pingTimer)
  clearInterval(uploadTimer)
  pingTimer = uploadTimer = null
  window.removeEventListener('online', onWake)
  document.removeEventListener('visibilitychange', onWake)
}

export function isRunning() {
  return pingTimer !== null
}

/** Resume pinging after a reload if a day is still open.
 *
 * This runs before bootstrap answers - a reload mid-day must not wait on a signal to carry on
 * recording - so the cached settings are read here. Without them a company that switched the
 * trail off would still collect a morning of fixes on every reload of a phone with no signal.
 */
export async function resumeIfDayOpen() {
  const cached = await getMeta('profile')
  if (cached) configure(cached.settings || {})
  const open = await getMeta('openDay')
  if (open) start()
}
