import { db, deviceUuid, getMeta, setMeta } from '../db'
import { api, ApiError } from '../api/client'
import { tryPosition } from '../lib/geo'
import { metresBetween } from '../lib/nearby'

/*
 * The GPS trail, recorded the way a delivery app follows its rider.
 *
 * Two modes, switched by what the rep is doing - the duty cycle every ride-hailing SDK uses,
 * because continuous GPS all day would not survive to lunch on a cheap phone:
 *
 *  STILL   - in a shop, at a counter, at home. A quiet fix every half minute or so, only to notice
 *            the rep has started moving; one is *kept* only every GPS Ping Interval (a heartbeat
 *            that says the phone is alive) or when it shows the rep has moved.
 *  MOVING  - riding between shops. The GPS stays on (`watchPosition`) and a fix is kept every
 *            Live Fix metres, no more often than every Live Fix seconds, plus one at every turn,
 *            so the line on the manager's map follows the streets instead of cutting across
 *            them. Uploads go every Live Upload seconds. The screen is held awake, because a
 *            browser app stops reporting the moment the phone locks. Three minutes without
 *            moving and it drops back to STILL.
 *
 * Every number is from FieldMate Settings and is re-read from the answer to each upload, so an
 * admin turning the load down - or pausing uploads outright - reaches every phone in the field
 * within one upload. Fixes are never thrown away for the server's sake: a paused or failing
 * server only makes the phone hold them longer.
 */

// Defaults; overridden by whatever bootstrap - and then each upload - returned.
let PING_SECONDS = 90
const UPLOAD_EVERY = 5 * 60 * 1000

// A move this far from the last fix the server has goes up straight away (still no more than
// once a minute - see MIN_GAP). Standing in a shop, the batch waits; riding, it goes at once.
export const MOVED_M = 50
let lastSent = null

// Whether this company tracks the trail at all. Default on, because that is the DocType's
// default and because a phone that has not reached bootstrap yet must not quietly stop
// recording a day somebody is already working.
let TRACKING = true

// FieldMate Settings -> Live Tracking.
const live = {
  on: true,
  fixSeconds: 10,
  fixMetres: 25,
  uploadSeconds: 15,
  wakeLock: true,
  paused: false,
}

// Never two uploads inside this window while still. Check-in, check-out and the app coming back
// to the foreground land within seconds of each other, and each upload is a radio wake-up.
const MIN_GAP = 60 * 1000
// How long without moving before the GPS is let go of.
export const STILL_AFTER_MS = 3 * 60 * 1000
// How often a still phone looks, with live tracking on, to notice the rep has set off.
const STILL_PROBE_SECONDS = 30
// A fix rougher than this is a cell tower's guess (the server ignores it for distance too). It
// may be a heartbeat, never the reason to start or stop moving.
export const MAX_FIX_ACC_M = 75
// A change of direction this sharp is a corner worth a point of its own.
export const TURN_DEGREES = 35
// The server takes 2000 a request; a long offline stretch at live rates can hold more.
const UPLOAD_CHUNK = 500
const MAX_BACKOFF = 5 * 60 * 1000
const TICK_MS = 5000

let tickTimer = null
let watchId = null
let wakeLock = null
let mode = 'still'
let lastKept = null     // { lat, lon, acc, at, hdg }
let lastMovedAt = 0
let lastProbeAt = 0
let lastFlushAt = 0
let flushing = null
let backoffUntil = 0
let failures = 0

export function configure(settings = {}) {
  if (settings.gps_ping_interval_seconds) PING_SECONDS = +settings.gps_ping_interval_seconds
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

  const wasLive = live.on
  if (settings.live_tracking === false) live.on = false
  else if (settings.live_tracking === true) live.on = true
  if (+settings.live_fix_seconds > 0) live.fixSeconds = +settings.live_fix_seconds
  if (+settings.live_fix_metres > 0) live.fixMetres = +settings.live_fix_metres
  if (+settings.live_upload_seconds > 0) live.uploadSeconds = +settings.live_upload_seconds
  if (typeof settings.keep_screen_on_while_moving === 'boolean') live.wakeLock = settings.keep_screen_on_while_moving
  if (typeof settings.pause_location_uploads === 'boolean') {
    // Un-paused: what was held goes up on the next tick rather than at the end of the wait.
    if (live.paused && !settings.pause_location_uploads) backoffUntil = 0
    live.paused = settings.pause_location_uploads
  }

  if (isRunning() && mode === 'moving') {
    if (wasLive && !live.on) goStill()
    else if (live.wakeLock) acquireWakeLock()
    else releaseWakeLock()
  }
}

export function isTracking() {
  return TRACKING
}

/** Where the tracker is, for the screens that show it and for tests. */
export function trackingState() {
  return { mode, live: { ...live }, running: isRunning(), wakeLock: !!wakeLock }
}

// ------------------------------------------------------------------ deciding what to keep

/** Compass bearing from a to b, in degrees. */
export function bearing(a, b) {
  const rad = (d) => (d * Math.PI) / 180
  const y = Math.sin(rad(b.lon - a.lon)) * Math.cos(rad(b.lat))
  const x = Math.cos(rad(a.lat)) * Math.sin(rad(b.lat)) -
    Math.sin(rad(a.lat)) * Math.cos(rad(b.lat)) * Math.cos(rad(b.lon - a.lon))
  return ((Math.atan2(y, x) * 180) / Math.PI + 360) % 360
}

function turn(from, to) {
  const d = Math.abs(from - to) % 360
  return d > 180 ? 360 - d : d
}

function metres(a, b) {
  return metresBetween({ latitude: a.lat, longitude: a.lon }, { latitude: b.lat, longitude: b.lon })
}

/** Whether a fix from the moving GPS is worth keeping, given the last one kept.
 *
 * Distance decides, not the clock: a point every `fixMetres` draws a road evenly whether the rep
 * is walking or riding, and a rep standing still adds nothing. The clock only sets a floor, so a
 * fast bike cannot fill the trail, and a ceiling, the heartbeat. A turn earns a point early,
 * because a corner is exactly what a straight line between two fixes gets wrong.
 */
export function shouldKeep(last, fix, cfg = {}) {
  const { fixSeconds = 10, fixMetres = 25, pingSeconds = 90 } = cfg
  if (!last) return true
  const elapsed = (fix.at - last.at) / 1000
  if (elapsed <= 0) return false
  if (elapsed >= pingSeconds) return true
  if (fix.acc > MAX_FIX_ACC_M) return false
  const d = metres(last, fix)
  // A move inside the fix's own uncertainty is not evidence of a move.
  const enough = d >= Math.max(fixMetres, fix.acc || 0)
  if (elapsed >= fixSeconds) return enough
  return elapsed >= 3 && d >= 15 && last.hdg != null && turn(last.hdg, bearing(last, fix)) >= TURN_DEGREES
}

function stamp(at) {
  return new Date(at).toISOString().slice(0, 19).replace('T', ' ')
}

async function keep(fix) {
  const previous = lastKept
  lastKept = { ...fix, hdg: previous && metres(previous, fix) >= 10 ? bearing(previous, fix) : previous?.hdg ?? null }
  await db.pings.add({ t: stamp(fix.at), lat: fix.lat, lon: fix.lon, acc: fix.acc, mock: fix.mock ? 1 : 0, sent: 0 })
  if (mode === 'still' && movedFar(lastSent, { latitude: fix.lat, longitude: fix.lon })) {
    flushSoon().catch(() => {})
  }
}

/** Has the phone gone far enough from what the server last heard to tell it now? */
export function movedFar(sent, pos, metresLimit = MOVED_M) {
  if (!sent || !pos) return false
  return metresBetween(
    { latitude: sent.lat, longitude: sent.lon },
    { latitude: pos.latitude, longitude: pos.longitude },
  ) > metresLimit
}

// ------------------------------------------------------------------ STILL: an occasional look

/** One quiet fix. Kept as a heartbeat or because it shows the rep has moved. */
async function probe() {
  const pos = await tryPosition()
  if (!pos) return false
  const fix = {
    lat: pos.latitude, lon: pos.longitude, acc: pos.accuracy_m,
    mock: pos.is_mock_location ? 1 : 0, at: Date.now(),
  }
  const moved = !!lastKept && fix.acc <= MAX_FIX_ACC_M &&
    metres(lastKept, fix) >= Math.max(MOVED_M, 2 * (fix.acc || 0))
  // With live tracking off this is the whole of the trail, so every look is kept, as before.
  if (!live.on || !lastKept || moved || fix.at - lastKept.at >= PING_SECONDS * 1000) await keep(fix)
  if (moved && live.on && isRunning()) goMoving()
  return true
}

// ------------------------------------------------------------------ MOVING: the GPS stays on

function onWatch(position) {
  const c = position.coords
  const fix = {
    lat: +c.latitude.toFixed(6),
    lon: +c.longitude.toFixed(6),
    acc: Math.round(c.accuracy),
    mock: c.mocked ? 1 : 0,
    at: position.timestamp || Date.now(),
  }
  const before = lastKept
  if (shouldKeep(before, fix, { fixSeconds: live.fixSeconds, fixMetres: live.fixMetres, pingSeconds: PING_SECONDS })) {
    if (!before || (fix.acc <= MAX_FIX_ACC_M && metres(before, fix) >= live.fixMetres)) lastMovedAt = Date.now()
    keep(fix).catch(() => {})
  }
  if (Date.now() - lastMovedAt > STILL_AFTER_MS) goStill()
}

function onWatchError(err) {
  // Permission taken away mid-day: the occasional look will fail the same way, quietly.
  if (err && err.code === 1) goStill()
}

function goMoving() {
  if (!live.on || mode === 'moving') return
  if (typeof navigator === 'undefined' || !navigator.geolocation?.watchPosition) return
  mode = 'moving'
  lastMovedAt = Date.now()
  watchId = navigator.geolocation.watchPosition(onWatch, onWatchError,
    { enableHighAccuracy: true, maximumAge: 3000, timeout: 30000 })
  acquireWakeLock()
  // Setting off is worth telling the map about now, not at the next five-minute batch.
  flushSoon().catch(() => {})
}

function goStill() {
  if (watchId !== null && typeof navigator !== 'undefined') navigator.geolocation?.clearWatch?.(watchId)
  watchId = null
  if (mode === 'moving') lastProbeAt = Date.now()
  mode = 'still'
  releaseWakeLock()
}

// A browser app is frozen when the screen locks, GPS and all. While the rep is moving with the
// app open, the screen is kept on - the same as a delivery rider's mounted phone. Released the
// moment they stop, so a phone left on a counter is allowed to sleep.
async function acquireWakeLock() {
  if (!live.wakeLock || wakeLock || mode !== 'moving') return
  if (typeof navigator === 'undefined' || !navigator.wakeLock?.request) return
  if (document.visibilityState !== 'visible') return
  try {
    const lock = await navigator.wakeLock.request('screen')
    if (mode !== 'moving') { lock.release().catch(() => {}); return }
    wakeLock = lock
    lock.addEventListener?.('release', () => { if (wakeLock === lock) wakeLock = null })
  } catch {
    wakeLock = null
  }
}

function releaseWakeLock() {
  const lock = wakeLock
  wakeLock = null
  lock?.release?.().catch(() => {})
}

// ------------------------------------------------------------------ sending

/** Send what has accumulated, in chunks the server accepts.
 *
 * Batched rather than sent per fix: the radio wake-up is the expensive part. A failure that is
 * not simply "no signal" backs off - 15 s, 30 s, a minute, up to five - so a struggling server is
 * not hammered by every phone in the field at once.
 */
export function flush() {
  if (!flushing) flushing = doFlush().finally(() => { flushing = null })
  return flushing
}

async function doFlush() {
  lastFlushAt = Date.now()
  if (!navigator.onLine) return { skipped: 'offline' }
  if (Date.now() < backoffUntil) return { skipped: 'backoff' }

  let sent = 0
  let result = {}
  for (let round = 0; round < 20; round++) {
    const pending = await db.pings.where('sent').equals(0).limit(UPLOAD_CHUNK).toArray()
    if (!pending.length) break
    try {
      const device = await deviceUuid()
      result = (await api.uploadPings(device, pending.map(({ t, lat, lon, acc, mock }) => ({
        t, lat, lon, acc, mock: !!mock,
      })))) || {}
    } catch (e) {
      // Keep them. An offline morning uploads in one go when signal returns.
      if (e instanceof ApiError && ['OFFLINE', 'AUTH_REQUIRED'].includes(e.code)) {
        return { sent, kept: pending.length }
      }
      failures += 1
      backoffUntil = Date.now() + Math.min(MAX_BACKOFF, 15000 * 2 ** (failures - 1))
      return { sent, error: e.message }
    }
    if (result.tracking) configure(result.tracking)
    if (result.held) {
      // Paused from FieldMate Settings. Nothing was saved; ask again when told to.
      backoffUntil = Date.now() + (+result.retry_after_s || 300) * 1000
      return { sent, held: pending.length }
    }
    failures = 0
    // Delete rather than mark: the server now holds them, and the phone has no reason to.
    await db.pings.bulkDelete(pending.map((p) => p.id))
    const newest = pending[pending.length - 1]
    lastSent = { lat: newest.lat, lon: newest.lon }
    sent += pending.length
    await setMeta('lastPingUploadAt', Date.now())
    if (pending.length < UPLOAD_CHUNK) break
  }
  return { ...result, sent }
}

/** Flush unless one just went out.
 *
 * This is what the moments that matter call - the day starting, a check-in, a check-out,
 * signal coming back, the app returning to the foreground.
 */
export async function flushSoon({ force = false } = {}) {
  const gap = mode === 'moving' && live.on ? live.uploadSeconds * 1000 : MIN_GAP
  if (!force && Date.now() - lastFlushAt < gap) return { skipped: 'too soon' }
  return flush()
}

export async function pendingPings() {
  return db.pings.where('sent').equals(0).count()
}

// ------------------------------------------------------------------ the clock

function tick() {
  const now = Date.now()
  if (mode === 'still') {
    const every = (live.on ? Math.min(PING_SECONDS, STILL_PROBE_SECONDS) : PING_SECONDS) * 1000
    if (now - lastProbeAt >= every) {
      lastProbeAt = now
      probe().catch(() => {})
    }
  } else if (now - lastMovedAt > STILL_AFTER_MS) {
    goStill()
  }
  const uploadEvery = mode === 'moving' && live.on ? live.uploadSeconds * 1000 : UPLOAD_EVERY
  if (now - lastFlushAt >= uploadEvery) flush().catch(() => {})
}

// Signal returning and the app being reopened are both moments where the desk is most likely to
// be looking and the phone is most likely to be holding a backlog - and, after the screen was
// locked, the moment to find out where the rep has got to.
function onWake() {
  if (document.visibilityState === 'hidden') return
  if (mode === 'moving') acquireWakeLock()
  else if (live.on) lastProbeAt = 0
  flushSoon().catch(() => {})
}

export function start() {
  stop()
  // Switched off: no fixes are taken, so there is nothing to upload and nothing to drain the
  // battery for. The server measures the day along the route visited instead.
  if (!TRACKING) return
  lastKept = null
  lastProbeAt = Date.now()
  tickTimer = setInterval(tick, TICK_MS)
  // The first fix goes up on its own rather than waiting out the batch window.
  probe().then((got) => {
    if (got) flushSoon({ force: true }).catch(() => {})
  }).catch(() => {})
  // A rep usually sets off right after starting the day or reopening the app. Begin moving;
  // three minutes standing still and it lets the GPS go.
  goMoving()
  window.addEventListener('online', onWake)
  document.addEventListener('visibilitychange', onWake)
}

export function stop() {
  clearInterval(tickTimer)
  tickTimer = null
  goStill()
  window.removeEventListener('online', onWake)
  document.removeEventListener('visibilitychange', onWake)
}

export function isRunning() {
  return tickTimer !== null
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
