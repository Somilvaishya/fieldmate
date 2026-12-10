/** The road from the rep to the next shop, and how long it takes.
 *
 * OSRM over OpenStreetMap - the same map data as the tiles, no key. The public server is a
 * demo with no uptime promise, so every failure (offline, slow, refused, no road found) falls
 * back to a straight line with a time estimated from distance. The map always has a line and
 * an ETA; it is only the shape of the line that depends on the network.
 *
 * To run our own OSRM later, change ROUTER - nothing else depends on where it lives.
 */
import { metresBetween } from './nearby'

export const ROUTER = 'https://router.project-osrm.org/route/v1/driving'

// A straight line under-reads the road by about a third in a city; a bike in market traffic
// averages well under 20 km/h once signals and parking are counted.
const DETOUR = 1.3
const KMH = 18

export function straightRoute(from, to) {
  const metres = metresBetween(from, to) * DETOUR
  return {
    points: [[from.latitude, from.longitude], [+to.latitude, +to.longitude]],
    metres: Math.round(metres),
    seconds: Math.round(metres / (KMH / 3.6)),
    road: false,
  }
}

export async function roadRoute(from, to, { fetchImpl = globalThis.fetch, timeoutMs = 6000 } = {}) {
  if (!fetchImpl || (typeof navigator !== 'undefined' && navigator.onLine === false)) {
    return straightRoute(from, to)
  }
  const controller = typeof AbortController !== 'undefined' ? new AbortController() : null
  const timer = controller ? setTimeout(() => controller.abort(), timeoutMs) : null
  try {
    const url = `${ROUTER}/${from.longitude},${from.latitude};${+to.longitude},${+to.latitude}` +
      '?overview=full&geometries=geojson'
    const res = await fetchImpl(url, controller ? { signal: controller.signal } : undefined)
    if (!res.ok) throw new Error(`router ${res.status}`)
    const body = await res.json()
    const route = body.code === 'Ok' && body.routes && body.routes[0]
    if (!route || !route.geometry?.coordinates?.length) throw new Error('no route')
    return {
      points: route.geometry.coordinates.map(([lng, lat]) => [lat, lng]),
      metres: Math.round(route.distance),
      seconds: Math.round(route.duration),
      road: true,
    }
  } catch {
    return straightRoute(from, to)
  } finally {
    if (timer) clearTimeout(timer)
  }
}

/** Seconds as whole minutes, never under one, split into hours past the hour. */
export function etaParts(seconds) {
  const total = Math.max(1, Math.round((seconds || 0) / 60))
  return { hours: Math.floor(total / 60), minutes: total % 60, total }
}

/** The point halfway along a line, by distance - where the ETA bubble sits. */
export function midpoint(points) {
  if (!points || !points.length) return null
  if (points.length === 1) return points[0]
  const legs = []
  let length = 0
  for (let i = 1; i < points.length; i++) {
    const m = metresBetween({ latitude: points[i - 1][0], longitude: points[i - 1][1] },
                            { latitude: points[i][0], longitude: points[i][1] })
    legs.push(m)
    length += m
  }
  let left = length / 2
  for (let i = 0; i < legs.length; i++) {
    if (left <= legs[i] || i === legs.length - 1) {
      const f = legs[i] ? Math.min(1, left / legs[i]) : 0
      const [a, b] = [points[i], points[i + 1]]
      return [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f]
    }
    left -= legs[i]
  }
  return points[points.length - 1]
}

/** Whether the rep has ridden far enough from where the road was last asked for to ask again. */
export function needsReroute(lastFrom, here, metres = 75) {
  if (!lastFrom) return true
  return metresBetween(lastFrom, here) > metres
}
