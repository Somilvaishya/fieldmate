/** Map markers: the rep as a rider picture, a numbered pin for each shop, a dark pin on the next stop.
 *
 * The pins are inline SVG so a colour is a parameter instead of another asset. The rider is a
 * picture, bundled by Vite and precached by the service worker, so it still shows with no signal.
 */

// The route-map design (Stitch, "Field Force High-Performance UI"): emerald for done, amber for
// a shop still waiting on its manager, slate for still to visit, near-black for the next stop.
export const SHOP_COLOURS = {
  visited: '#006c49',
  next: '#131b2e',
  pending: '#996100',
  todo: '#434655',
}

/** A shop on the route: a teardrop in its state's colour, its route number in white. */
export function shopSvg(colour, label = '') {
  return `<svg viewBox="0 0 34 42" width="34" height="42" aria-hidden="true">
    <path d="M17 40 C17 40 3 26 3 16.5 A14 14 0 0 1 31 16.5 C31 26 17 40 17 40 Z" fill="${colour}"
          stroke="#fff" stroke-width="2.5" filter="drop-shadow(0 2px 2px rgba(0,0,0,.25))"/>
    ${label === ''
      ? '<path d="M11 11 L23 11 L24.5 15 L9.5 15 Z M10.5 15.5 h13 v7 h-13 z" fill="#fff"/>'
      : `<text x="17" y="21.5" text-anchor="middle" font-size="13" font-weight="700" fill="#fff" font-family="Inter, sans-serif">${label}</text>`}
  </svg>`
}

/** The rep: the delivery-rider picture in a white disc on a soft blue halo. The picture faces
 * right; `facingLeft` mirrors it so the rider points the way the rep is riding. */
export function riderBadgeHtml(src, facingLeft = false) {
  return `<div class="fm-rider${facingLeft ? ' left' : ''}">` +
    `<span class="fm-rider-disc"><img src="${src}" alt="" width="44" height="44" draggable="false"></span></div>`
}

/** What state a shop on today's route is in, for its colour. */
export function shopState(shop, visited, nextName) {
  if (visited.has(shop.name)) return 'visited'
  if (shop.name === nextName) return 'next'
  if (shop.approval_status && shop.approval_status !== 'Approved') return 'pending'
  return 'todo'
}

/** Where the rep is heading: a dark teardrop pin with a storefront in it. */
export function destinationSvg(colour = '#131b2e') {
  return `<svg viewBox="0 0 40 52" width="40" height="52" aria-hidden="true">
    <ellipse cx="20" cy="49" rx="7" ry="2.5" fill="rgba(0,0,0,.25)"/>
    <path d="M20 47 C20 47 3 30 3 19 A17 17 0 0 1 37 19 C37 30 20 47 20 47 Z" fill="${colour}"
          stroke="#fff" stroke-width="2"/>
    <path d="M11.5 12 L28.5 12 L30 16.5 L10 16.5 Z" fill="#fff"/>
    <rect x="12" y="16.5" width="16" height="9" fill="#fff"/>
    <rect x="18" y="19" width="4" height="6.5" fill="${colour}"/>
  </svg>`
}

/** Whether a move from one fix to the next goes west, so the rider should face left.
 * Keeps the last answer when the move is too small to tell (GPS jitter at a standstill). */
export function facesLeft(from, to, previous = false) {
  if (!from || !to) return previous
  const dLng = to.longitude - from.longitude
  if (Math.abs(dLng) < 0.00005) return previous
  return dLng < 0
}
