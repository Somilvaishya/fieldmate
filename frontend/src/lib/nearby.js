/** Is the shop a rep is about to add already on this phone?
 *
 * The same shop added twice - by two reps, or by one who did not find it in the list - is two
 * outlets with half the history each, and a manager approving both. Same mobile number is the
 * same shop wherever the pin landed; the same name within a short walk is very likely it too.
 */

const EARTH_M = 6371000
export const NEAR_M = 30

export function metresBetween(a, b) {
  const rad = (d) => (d * Math.PI) / 180
  const dLat = rad(b.latitude - a.latitude)
  const dLon = rad(b.longitude - a.longitude)
  const h = Math.sin(dLat / 2) ** 2 +
    Math.cos(rad(a.latitude)) * Math.cos(rad(b.latitude)) * Math.sin(dLon / 2) ** 2
  return 2 * EARTH_M * Math.asin(Math.sqrt(h))
}

function plainName(name) {
  return String(name || '').toLowerCase().replace(/[^a-z0-9ऀ-ॿ]/g, '')
}

function hasPin(row) {
  return row && Number.isFinite(+row.latitude) && Number.isFinite(+row.longitude) &&
    !(+row.latitude === 0 && +row.longitude === 0)
}

/** The first existing shop that looks like this one, with why, or null. */
export function likelyDuplicate(shops, draft) {
  const mobile = String(draft.mobile_no || '').trim()
  const name = plainName(draft.outlet_name)
  for (const shop of shops || []) {
    if (mobile && String(shop.mobile_no || '').trim() === mobile) {
      return { shop, reason: 'mobile' }
    }
  }
  if (!hasPin(draft) || !name) return null
  for (const shop of shops || []) {
    if (!hasPin(shop)) continue
    const other = plainName(shop.outlet_name)
    if (!other) continue
    const close = metresBetween(draft, { latitude: +shop.latitude, longitude: +shop.longitude })
    if (close <= NEAR_M && (other === name || other.includes(name) || name.includes(other))) {
      return { shop, reason: 'near', metres: Math.round(close) }
    }
  }
  return null
}

/** Where to ride next: the nearest shop still to visit, or the next one in route order when the
 * phone has no fix yet. A rep who has gone out of order is sent to what is closest, the way a
 * delivery app re-plans around where the rider actually is. */
export function nextStop(shops, visited, here) {
  const left = (shops || []).filter((s) => !visited.has(s.name))
  if (!left.length) return null
  const pinned = left.filter(hasPin)
  if (here && pinned.length) {
    let best = null
    for (const shop of pinned) {
      const m = metresBetween(here, { latitude: +shop.latitude, longitude: +shop.longitude })
      if (!best || m < best.metres) best = { shop, metres: Math.round(m) }
    }
    return best
  }
  const first = [...left].sort((a, b) => (a.sequence || 0) - (b.sequence || 0))[0]
  return { shop: first, metres: null }
}
