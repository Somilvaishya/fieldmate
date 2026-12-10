/** Map markers drawn as inline SVG: a rider for the rep, a storefront pin for each shop.
 *
 * SVG rather than image files so they need nothing from the network - the map has to work at a
 * counter with no signal - and so a colour is a parameter instead of another asset.
 */

export const SHOP_COLOURS = {
  visited: '#16a34a',
  next: '#2563eb',
  pending: '#d97706',
  todo: '#475569',
}

export function riderSvg(colour = '#2563eb') {
  return `<svg viewBox="0 0 48 48" width="44" height="44" aria-hidden="true">
    <circle cx="24" cy="24" r="22" fill="#fff" stroke="${colour}" stroke-width="3"/>
    <circle cx="15" cy="32" r="5" fill="none" stroke="${colour}" stroke-width="2.5"/>
    <circle cx="34" cy="32" r="5" fill="none" stroke="${colour}" stroke-width="2.5"/>
    <path d="M15 32 L22 32 L27 24 L33 24 L34 32" fill="none" stroke="${colour}" stroke-width="2.5" stroke-linejoin="round"/>
    <path d="M27 24 L24 18 L19 18" fill="none" stroke="${colour}" stroke-width="2.5" stroke-linecap="round"/>
    <circle cx="26" cy="11" r="3.2" fill="${colour}"/>
    <path d="M26 14 L24 19 L29 22" fill="none" stroke="${colour}" stroke-width="2.5" stroke-linecap="round"/>
  </svg>`
}

export function shopSvg(colour, label = '') {
  return `<svg viewBox="0 0 32 42" width="32" height="42" aria-hidden="true">
    <path d="M16 41 C16 41 2 25 2 15.5 A14 14 0 0 1 30 15.5 C30 25 16 41 16 41 Z" fill="${colour}" stroke="#fff" stroke-width="1.5"/>
    <path d="M8.5 9 L23.5 9 L25 13 L7 13 Z" fill="#fff"/>
    <rect x="9" y="13" width="14" height="8" fill="#fff"/>
    ${label === '' ? '<rect x="14" y="15" width="4" height="6" fill="' + colour + '"/>'
      : `<text x="16" y="20" text-anchor="middle" font-size="7.5" font-weight="700" fill="${colour}" font-family="sans-serif">${label}</text>`}
  </svg>`
}

/** What state a shop on today's route is in, for its colour. */
export function shopState(shop, visited, nextName) {
  if (visited.has(shop.name)) return 'visited'
  if (shop.name === nextName) return 'next'
  if (shop.approval_status && shop.approval_status !== 'Approved') return 'pending'
  return 'todo'
}

/** The rep as a delivery rider seen from the side: scooter, helmet, a box on the back.
 * Faces right; `facingLeft` mirrors it so the rider points the way they are riding. */
export function scooterSvg(colour = '#dc2626', facingLeft = false) {
  const flip = facingLeft ? ' transform="translate(56 0) scale(-1 1)"' : ''
  return `<svg viewBox="0 0 56 56" width="52" height="52" aria-hidden="true">
    <ellipse cx="28" cy="50" rx="21" ry="3.5" fill="rgba(0,0,0,.22)"/>
    <g${flip}>
      <rect x="4" y="13" width="16" height="15" rx="2.5" fill="${colour}" stroke="#7f1d1d" stroke-width="1"/>
      <rect x="4" y="18.5" width="16" height="2.5" fill="rgba(255,255,255,.55)"/>
      <path d="M21 31 L25 19 Q27 15 31 17 L34 25 L41 27" fill="none" stroke="#1f2937"
            stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/>
      <circle cx="30" cy="10" r="6" fill="${colour}" stroke="#7f1d1d" stroke-width="1"/>
      <path d="M31.5 7.5 h5 a1.5 1.5 0 0 1 0 4.5 h-5 z" fill="#111827"/>
      <path d="M7 39 Q7 31 17 31 L34 31 L38 22 L42 22 L45 34 Q46.5 39 42 40.5 L13 40.5 Z"
            fill="${colour}" stroke="#7f1d1d" stroke-width="1"/>
      <path d="M40 22 L43 15.5" stroke="#111827" stroke-width="2.5" stroke-linecap="round"/>
      <circle cx="14" cy="42" r="6" fill="#111827"/><circle cx="14" cy="42" r="2.4" fill="#d1d5db"/>
      <circle cx="42" cy="42" r="6" fill="#111827"/><circle cx="42" cy="42" r="2.4" fill="#d1d5db"/>
    </g>
  </svg>`
}

/** Where the rep is heading: a dark teardrop pin with a storefront in it. */
export function destinationSvg(colour = '#111827') {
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
