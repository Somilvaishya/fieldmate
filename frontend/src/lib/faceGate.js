/** The selfie face check, as a rule about what a rep is made to do - which is as little as possible.
 *
 * **The check may ask, never block.** A rep who cannot start the day cannot work, and a face
 * detector is a 14 MB program running on a phone that may be four years old, offline, or short of
 * memory. So there are only two things that can stop a rep, and both are the detector working:
 * it looked, and it said there is no face, more than one, or one too small to know. Even then the
 * rep is asked to retake, and after two tries is let through (`Overridden`, recorded).
 *
 * Everything else - no signal and the detector never fetched, a phone that cannot run WebAssembly,
 * a timeout, an exception, a phone that crashed the last time it tried - lets the day start with
 * the photo marked `Unchecked`. That is the offline answer: the check is a bonus where it works
 * and invisible where it does not.
 *
 * What the phone says is a note for a manager, not proof: it is told, not verified, by the server.
 */
import { loadFaceEngine } from './faceEngine'

/** How long the rep waits for the detector to load, and then for it to look. */
export const LOAD_MS = 10000
export const LOOK_MS = 15000

/** A phone reporting less memory than this does not run the detector at all. */
const MIN_MEMORY_GB = 2

/** The engine's verdicts that mean "this is not a usable selfie" - the only ones that can ask for
 * a retake. `not_image`, `unreadable`, `unsupported` and `load_failed` are the check failing, not
 * the photo, and are never held against the rep. */
const ABOUT_THE_PHOTO = ['no_face', 'many_faces', 'too_small']

/** After this many failed retakes the rep may use the photo anyway. */
export const RETAKES_BEFORE_OVERRIDE = 2

// A browser that kills the page while the detector runs leaves this behind. Two such deaths and
// this phone stops being asked - a check that closes the app is worse than no check.
const RUNNING = 'fm_face_running'
const DEATHS = 'fm_face_deaths'
const GIVE_UP_AFTER = 2

function store() {
  try {
    return window.localStorage
  } catch {
    return null
  }
}

function read(key) {
  try {
    return store()?.getItem(key) ?? null
  } catch {
    return null
  }
}

function write(key, value) {
  try {
    if (value === null) store()?.removeItem(key)
    else store()?.setItem(key, String(value))
  } catch {
    // Storage the browser refuses. The check still runs; it just cannot remember a crash.
  }
}

/** Once per page load: was the last run cut short? Then count it. */
function noteLastRun() {
  if (read(RUNNING) === null) return
  write(RUNNING, null)
  write(DEATHS, (Number(read(DEATHS)) || 0) + 1)
}
noteLastRun()

let active = 0

/** Mark the detector as running for as long as `work` takes, so a crash leaves a trace. */
async function guarded(work) {
  if (active === 0) write(RUNNING, Date.now())
  active += 1
  try {
    return await work()
  } finally {
    active -= 1
    if (active === 0) write(RUNNING, null)
  }
}

function timeout(promise, ms) {
  let timer
  const clock = new Promise((_, reject) => {
    timer = setTimeout(() => reject(new Error('timeout')), ms)
  })
  return Promise.race([promise, clock]).finally(() => clearTimeout(timer))
}

/** Can this phone be asked to run the detector at all? */
export function deviceCanRun() {
  const memory = typeof navigator !== 'undefined' ? navigator.deviceMemory : undefined
  if (memory !== undefined && memory < MIN_MEMORY_GB) return false
  return (Number(read(DEATHS)) || 0) < GIVE_UP_AFTER
}

/** Is the check switched on for this rep, and is this phone one that should run it? */
export function wanted(settings) {
  // `=== true`, not "not false": an older server that has never heard of the switch sends
  // nothing, and a check nobody asked for must not start.
  return settings?.selfie_face_check === true && deviceCanRun()
}

/** Start fetching and compiling the detector, so it is ready when the photo arrives.
 * Resolves true when ready, false otherwise. Never rejects and never waits on the caller. */
export function warmUp(settings) {
  if (!wanted(settings)) return Promise.resolve(false)
  return guarded(async () => {
    const engine = await loadFaceEngine()
    return await engine.warmUp()
  }).catch(() => false)
}

/**
 * Look at a selfie.
 *
 * Resolves to `{ status, code, faces }` and **never rejects**:
 *   - `skipped`   the switch is off (or this phone is excluded). Nothing is said about the photo.
 *   - `passed`    exactly one face.
 *   - `failed`    the detector looked and the photo is not usable; `code` says why.
 *   - `unchecked` the detector could not run. The day starts anyway.
 */
export async function verifySelfie(file, settings) {
  if (!wanted(settings)) return { status: 'skipped', code: 'off' }

  try {
    const verdict = await guarded(async () => {
      const engine = await timeout(loadFaceEngine(), LOAD_MS)
      return await timeout(engine.checkFace(file), LOOK_MS)
    })
    if (verdict?.ok) {
      write(DEATHS, null)
      return { status: 'passed', code: 'ok', faces: verdict.faces }
    }
    if (ABOUT_THE_PHOTO.includes(verdict?.code)) {
      write(DEATHS, null)
      return { status: 'failed', code: verdict.code, faces: verdict.faces ?? 0 }
    }
    return { status: 'unchecked', code: verdict?.code || 'unknown' }
  } catch (e) {
    return { status: 'unchecked', code: e?.message === 'timeout' ? 'timeout' : 'error' }
  }
}

/** The word the server keeps for a finished check, or undefined to say nothing. */
export function noteFor(status, { overridden = false } = {}) {
  if (overridden) return 'Overridden'
  if (status === 'passed') return 'Passed'
  if (status === 'unchecked') return 'Unchecked'
  return undefined
}
