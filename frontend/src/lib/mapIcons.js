/** Map markers: the rep as a rider seen from above, a numbered pin for each shop, a dark pin on the next stop.
 *
 * All inline SVG, so a colour is a parameter instead of another asset, and everything still shows
 * with no signal.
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

/** The rep: a rider on a scooter seen from above, as Ola, Uber and Rapido draw their vehicles,
 * over a pulsing blue halo. Seen from above so it can be turned to any heading - the old side-view
 * picture could only be mirrored, and turned to face north it rode up a wall. The same drawing
 * as the manager's Live Map, so the rep and the manager see the same rider.
 * `heading` is a compass bearing; 0 faces north. */
export const RIDER_SVG = `<svg viewBox="0 0 24 40" width="22" height="37" aria-hidden="true">
  <ellipse cx="12.6" cy="21" rx="8" ry="17" fill="rgba(15,23,42,.18)"/>
  <rect x="10.4" y="0.8" width="3.2" height="8" rx="1.6" fill="#1F2937"/>
  <rect x="10.4" y="31" width="3.2" height="8" rx="1.6" fill="#1F2937"/>
  <path d="M8.6 7.5h6.8l1.2 6v17.5a3.6 3.6 0 0 1-3.6 3.6h-2a3.6 3.6 0 0 1-3.6-3.6V13.5z" fill="#EA580C"/>
  <path d="M3.5 9.6h17" stroke="#1F2937" stroke-width="1.8" stroke-linecap="round"/>
  <rect x="6.6" y="24.5" width="10.8" height="9.5" rx="1.6" fill="#FBBF24" stroke="#B45309" stroke-width="0.9"/>
  <path d="M6.6 29.2h10.8" stroke="#B45309" stroke-width="0.7"/>
  <ellipse cx="12" cy="18.5" rx="6.6" ry="4.2" fill="#F97316"/>
  <path d="M6.2 17.6 4.2 11.2M17.8 17.6l2-6.4" stroke="#F97316" stroke-width="2" stroke-linecap="round"/>
  <circle cx="12" cy="16.6" r="3.7" fill="#FB923C" stroke="#C2410C" stroke-width="0.8"/>
  <path d="M9.4 14.6a3.7 3.7 0 0 1 5.2 0" stroke="#1E293B" stroke-width="1.3" fill="none" stroke-linecap="round"/>
</svg>`

export function riderHtml(heading = 0) {
  return '<div class="fm-rider"><span class="fm-rider-halo"></span>' +
    `<div class="fm-rider-body" style="transform:rotate(${Number(heading) || 0}deg)">${RIDER_SVG}</div></div>`
}

/** Compass bearing from one fix to the next, or `previous` when the move is too small to say -
 * a phone standing still wanders a few metres, and the rider must not spin on the spot. */
export function headingBetween(from, to, previous = null, minMetres = 8) {
  if (!from || !to) return previous
  const rad = (d) => (d * Math.PI) / 180
  const dLat = rad(to.latitude - from.latitude)
  const dLon = rad(to.longitude - from.longitude)
  const h = Math.sin(dLat / 2) ** 2 +
    Math.cos(rad(from.latitude)) * Math.cos(rad(to.latitude)) * Math.sin(dLon / 2) ** 2
  if (2 * 6371000 * Math.asin(Math.sqrt(h)) < minMetres) return previous
  const y = Math.sin(dLon) * Math.cos(rad(to.latitude))
  const x = Math.cos(rad(from.latitude)) * Math.sin(rad(to.latitude)) -
    Math.sin(rad(from.latitude)) * Math.cos(rad(to.latitude)) * Math.cos(dLon)
  return ((Math.atan2(y, x) * 180) / Math.PI + 360) % 360
}

/** The way to turn from one angle to another the short way round: 350 -> 10 is +20, not -340.
 * Returns the new unwrapped angle, so a CSS transition takes the short path too. */
export function turnTowards(current, target) {
  if (current == null) return target
  return current + ((((target - current) % 360) + 540) % 360 - 180)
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

