/** Where the selfie face detector lives, and nothing else.
 *
 * The detector is 14 MB (a WebAssembly runtime and a model), so it is not in the app bundle: it
 * is served as plain files under `face/`, loaded the first time it is wanted, and kept by the
 * service worker after that (`runtimeCaching` in vite.config.js) so it also works with no signal.
 *
 * Kept this small on purpose. Everything that decides *whether* to use it - and what to do when it
 * cannot be had - is in `faceGate.js`, which imports this and is tested against a stand-in for it.
 */

const BASE = `${import.meta.env.BASE_URL}face/`

// Set by vite.config.js to a hash of the files. The files are not renamed with a hash, and
// /assets is cached hard, so this is what makes a phone fetch a new detector when there is one.
// Absent under the test runner and the dev server, where nothing is served from here anyway.
const VERSION = typeof __FACE_VERSION__ !== 'undefined' ? __FACE_VERSION__ : 'dev'

let loading = null

/** The face_check.js module. Rejects when it cannot be fetched (no signal and never cached). */
export function loadFaceEngine() {
  if (!loading) {
    // `@vite-ignore`: the URL is built at run time on purpose. face_check.js is a file served
    // beside the app, not something Vite should find and bundle.
    loading = import(/* @vite-ignore */ `${BASE}face_check.js?v=${VERSION}`).catch((error) => {
      loading = null
      throw error
    })
  }
  return loading
}
