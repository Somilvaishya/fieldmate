/**
 * What this phone has said yes or no to: location, camera, notifications.
 *
 * **A web app can read these and can ask once. It cannot do more, and this file does not pretend
 * to.** Chrome keeps them as *site* permissions, not as Android app permissions - which is why the
 * phone's own "App info" page lists only Notifications and none of the rest.
 *
 *  - `on`         the browser has been told yes.
 *  - `not_asked`  it has not been asked yet. `ask()` can show the phone's own box.
 *  - `off`        somebody said no. **Nothing here can undo that** - not a script, not a button.
 *                 The screen shows the steps instead, and `status()` is read again afterwards.
 *  - `unsupported` this browser cannot do it at all.
 *
 * Every function answers rather than throws. A permission check that raised would take a screen
 * down over a question that has a perfectly good "I don't know" answer.
 */

export const KINDS = ['location', 'camera', 'notifications']

// The names the Permissions API knows them by.
const API_NAME = { location: 'geolocation', camera: 'camera' }

function fromState(state) {
  if (state === 'granted') return 'on'
  if (state === 'denied') return 'off'
  return 'not_asked'
}

/** The current answer for one permission. */
export async function status(kind) {
  try {
    if (kind === 'notifications') {
      if (typeof Notification === 'undefined') return 'unsupported'
      return fromState(Notification.permission === 'default' ? 'prompt' : Notification.permission)
    }
    if (kind === 'location' && !navigator.geolocation) return 'unsupported'
    if (kind === 'camera' && !navigator.mediaDevices?.getUserMedia) return 'unsupported'

    // Not every browser can be asked ("camera" is rejected by some). Not knowing is "not asked":
    // the worst outcome is a button that shows the phone's own box, which is harmless.
    if (!navigator.permissions?.query) return 'not_asked'
    const result = await navigator.permissions.query({ name: API_NAME[kind] })
    return fromState(result.state)
  } catch {
    return 'not_asked'
  }
}

/** All three at once, as `{ location, camera, notifications }`. */
export async function statuses() {
  const answers = await Promise.all(KINDS.map((k) => status(k)))
  return Object.fromEntries(KINDS.map((k, i) => [k, answers[i]]))
}

/**
 * Show the phone's own "Allow?" box for one permission, and answer what it ended up as.
 *
 * Only does anything while it is `not_asked`. Asking again after a "no" shows nothing at all in
 * Chrome - the call simply fails at once - so callers are expected to check first and draw the
 * steps instead.
 */
export async function ask(kind) {
  try {
    if (kind === 'location') {
      await new Promise((resolve, reject) =>
        navigator.geolocation.getCurrentPosition(resolve, reject,
          { timeout: 15000, maximumAge: 60000 }))
    } else if (kind === 'camera') {
      const stream = await navigator.mediaDevices.getUserMedia({ video: true })
      // Opened only to raise the question. Left running it would keep the camera lamp lit.
      stream.getTracks().forEach((track) => track.stop())
    } else if (kind === 'notifications') {
      await Notification.requestPermission()
    }
  } catch (e) {
    // The user said no (1 / NotAllowedError), or there was no fix in time (3). Only the first is
    // a "no", and `status()` will say which.
    if (e && (e.code === 1 || e.name === 'NotAllowedError' || e.name === 'SecurityError')) {
      const now = await status(kind)
      return now === 'not_asked' ? 'off' : now
    }
  }
  return status(kind)
}

/** The two the app cannot work without. Notifications are a convenience and never block a day. */
export const NEEDED = ['location', 'camera']

/** Which of the needed ones are not working, in a fixed order. */
export function problems(all) {
  return NEEDED.filter((k) => all[k] === 'off' || all[k] === 'not_asked')
}
