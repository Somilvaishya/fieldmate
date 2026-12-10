<script setup>
// Today's route, read the way a delivery rider reads theirs: a scooter where the rep is, the
// road to the next shop drawn in blue with "12 min away" on it, a dark pin on that shop, and the
// rest of the day's shops as small numbered pins. A card at the bottom - in thumb reach - names
// the next shop and hands the turn-by-turn to Google Maps.
//
// OpenStreetMap tiles, muted to grey so the route and pins carry the colour. The road comes from
// OSRM (lib/routing); with no signal it falls back to a dotted straight line and an estimate,
// so the screen never goes blank at a counter.
import { ref, computed, onMounted, onUnmounted, watch } from 'vue'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import { api } from '../api/client'
import { getMeta, setMeta } from '../db'
import * as visitStore from '../stores/visit'
import { nextStop } from '../lib/nearby'
import { scooterSvg, destinationSvg, shopSvg, shopState, facesLeft, SHOP_COLOURS } from '../lib/mapIcons'
import { roadRoute, straightRoute, etaParts, midpoint, needsReroute } from '../lib/routing'
import Icon from '../components/Icon.vue'
import { t } from '../lib/i18n'

const box = ref(null)
const beat = ref(null)
const done = ref([])
const here = ref(null)
const route = ref(null)
const error = ref('')

const shops = computed(() => beat.value?.outlets || [])
const visited = computed(
  () => new Set(done.value.filter((v) => v.state === 'closed').map((v) => v.outlet))
)
const next = computed(() => nextStop(shops.value, visited.value, here.value))
const hasPin = (s) => !!s && Number.isFinite(+s.latitude) && Number.isFinite(+s.longitude) &&
  !(+s.latitude === 0 && +s.longitude === 0)
const pinned = computed(() => shops.value.filter(hasPin))

let map = null
let shopLayer = null
let routeLayer = null
let rider = null
let ring = null
let watchId = null
let fitted = false
let facingLeft = false
let routedFrom = null
let routedTo = null
let routing = false

function etaText(seconds) {
  const { hours, minutes } = etaParts(seconds)
  return hours ? t('{h} h {m} min', { h: hours, m: minutes }) : t('{n} min', { n: minutes })
}

function distanceText(metres) {
  return metres < 1000 ? t('{m} m', { m: metres }) : t('{km} km', { km: (metres / 1000).toFixed(1) })
}

function navigateUrl(shop) {
  return `https://www.google.com/maps/dir/?api=1&destination=${shop.latitude},${shop.longitude}&travelmode=driving`
}

function drawShops() {
  if (!map) return
  shopLayer.clearLayers()
  const nextName = next.value?.shop?.name
  const ordered = [...pinned.value].sort((a, b) => (a.sequence || 0) - (b.sequence || 0))
  ordered.forEach((shop, i) => {
    const state = shopState(shop, visited.value, nextName)
    const icon = state === 'next'
      ? L.divIcon({ className: 'fm-pin', html: destinationSvg(), iconSize: [40, 52], iconAnchor: [20, 48] })
      : L.divIcon({ className: 'fm-pin', html: shopSvg(SHOP_COLOURS[state], String(shop.sequence || i + 1)),
                    iconSize: [32, 42], iconAnchor: [16, 41] })
    L.marker([+shop.latitude, +shop.longitude], { icon, zIndexOffset: state === 'next' ? 500 : 0 })
      .bindPopup(`<b>${escape(shop.outlet_name)}</b><br>${stateLabel(state)}` +
        `<br><a href="#/outlet/${encodeURIComponent(shop.name)}">${t('Open shop')}</a>`)
      .addTo(shopLayer)
  })
  fit()
}

function drawRoute() {
  if (!map) return
  routeLayer.clearLayers()
  const r = route.value
  if (!r) return
  if (r.road) {
    // A white casing under the blue line, so the route reads over any street colour.
    L.polyline(r.points, { color: '#fff', weight: 9, opacity: 0.9, lineCap: 'round', lineJoin: 'round' })
      .addTo(routeLayer)
    L.polyline(r.points, { color: '#2563eb', weight: 5, opacity: 1, lineCap: 'round', lineJoin: 'round' })
      .addTo(routeLayer)
  } else {
    L.polyline(r.points, { color: '#16a34a', weight: 5, dashArray: '1 10', lineCap: 'round' })
      .addTo(routeLayer)
  }
  const mid = midpoint(r.points)
  if (mid) {
    L.marker(mid, {
      interactive: false,
      icon: L.divIcon({ className: 'fm-pin',
                        html: `<div class="fm-eta"><b>${escape(etaText(r.seconds))}</b><span>${escape(t('away'))}</span></div>`,
                        iconSize: [78, 40], iconAnchor: [39, 20] }),
      zIndexOffset: 800,
    }).addTo(routeLayer)
  }
}

// Ask for the road again only when the target changed or the rep has ridden a real distance -
// a fix every few seconds must not become a request every few seconds.
async function reroute() {
  const target = next.value?.shop
  if (!here.value || !hasPin(target)) {
    route.value = null
    routedTo = null
    drawRoute()
    return
  }
  if (routing) return
  if (routedTo === target.name && !needsReroute(routedFrom, here.value)) return
  routing = true
  const from = { ...here.value }
  // Draw the straight line at once so the screen answers immediately; the road replaces it.
  if (routedTo !== target.name) {
    route.value = straightRoute(from, target)
    drawRoute()
  }
  try {
    route.value = await roadRoute(from, target)
    routedFrom = from
    routedTo = target.name
    drawRoute()
    fit()
  } finally {
    routing = false
  }
}

// Frame the rider and the next shop together, once; after that the rep's own panning wins
// until they press the recentre button.
function fit() {
  if (!map || fitted) return
  const target = next.value?.shop
  const points = []
  if (here.value) points.push([here.value.latitude, here.value.longitude])
  if (hasPin(target)) points.push([+target.latitude, +target.longitude])
  if (route.value) points.push(...route.value.points)
  if (points.length < 2) {
    // No rider or no next shop yet: show the whole day's route instead.
    points.push(...pinned.value.map((s) => [+s.latitude, +s.longitude]))
  }
  if (!points.length) return
  map.fitBounds(points, { padding: [60, 60], maxZoom: 17 })
  fitted = !!here.value && hasPin(target)
}

function recentre() {
  fitted = false
  fit()
}

function stateLabel(state) {
  return {
    visited: t('Visited'), next: t('Next stop'), pending: t('Waiting for approval'),
    todo: t('Still to visit'),
  }[state]
}

function escape(text) {
  return String(text || '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]))
}

function riderIcon() {
  return L.divIcon({ className: 'fm-pin', html: scooterSvg('#dc2626', facingLeft),
                     iconSize: [52, 52], iconAnchor: [26, 46] })
}

function placeRider(pos) {
  if (!map) return
  const prev = here.value
  here.value = { latitude: pos.coords.latitude, longitude: pos.coords.longitude,
                 accuracy: Math.round(pos.coords.accuracy) }
  const turned = facesLeft(prev, here.value, facingLeft)
  const at = [here.value.latitude, here.value.longitude]
  if (!rider) {
    facingLeft = turned
    ring = L.circle(at, { radius: here.value.accuracy, color: '#2563eb', weight: 1,
                          fillOpacity: 0.06 }).addTo(map)
    rider = L.marker(at, { icon: riderIcon(), zIndexOffset: 1000 }).addTo(map)
  } else {
    rider.setLatLng(at)
    ring.setLatLng(at).setRadius(here.value.accuracy)
    if (turned !== facingLeft) {
      facingLeft = turned
      rider.setIcon(riderIcon())
    }
  }
  reroute()
}

async function load() {
  beat.value = await getMeta('todayBeat')
  done.value = await visitStore.todaysVisits()
  try {
    const fresh = await api.todayBeat()
    if (fresh) {
      beat.value = fresh
      await setMeta('todayBeat', fresh)
    }
  } catch {
    // Offline: the copy on the phone is the route.
  }
}

onMounted(async () => {
  map = L.map(box.value, { zoomControl: false }).setView([22.5, 79], 5)
  L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
    maxZoom: 19, attribution: '&copy; OpenStreetMap contributors',
  }).addTo(map)
  shopLayer = L.layerGroup().addTo(map)
  routeLayer = L.layerGroup().addTo(map)

  if (navigator.geolocation) {
    watchId = navigator.geolocation.watchPosition(placeRider, () => {
      error.value = t('Could not read your location.')
    }, { enableHighAccuracy: true, maximumAge: 10000, timeout: 20000 })
  }
  await load()
  drawShops()
})

watch([shops, visited, () => next.value?.shop?.name], () => {
  drawShops()
  reroute()
})

onUnmounted(() => {
  if (watchId !== null) navigator.geolocation.clearWatch(watchId)
  if (map) map.remove()
  map = null
})
</script>

<template>
  <div class="routemap">
    <div ref="box" class="map"></div>

    <RouterLink to="/" class="round back" :aria-label="t('Back')">
      <Icon name="back" size="22" />
    </RouterLink>
    <button v-if="here" class="round me" :aria-label="t('Where am I')" @click="recentre">
      <svg viewBox="0 0 24 24" width="24" height="24" aria-hidden="true">
        <circle cx="12" cy="12" r="7" fill="none" stroke="currentColor" stroke-width="2"/>
        <circle cx="12" cy="12" r="3" fill="currentColor"/>
        <path d="M12 1v4M12 19v4M1 12h4M19 12h4" stroke="currentColor" stroke-width="2"/>
      </svg>
    </button>

    <div class="card">
      <p v-if="!shops.length" class="muted">{{ t('No route for today.') }}</p>
      <template v-else-if="next">
        <div class="head">
          <div class="who">
            <span class="eyebrow">{{ t('Next stop') }}</span>
            <b class="name">{{ next.shop.outlet_name }}</b>
          </div>
          <div v-if="route" class="eta">
            <b>{{ etaText(route.seconds) }}</b>
            <span>{{ distanceText(route.metres) }}</span>
          </div>
        </div>
        <span class="muted">
          {{ t('{done} of {total} shops done', { done: visited.size, total: shops.length }) }}
          <template v-if="route && !route.road"> · {{ t('Estimated, no road data') }}</template>
        </span>
        <div class="actions">
          <a v-if="hasPin(next.shop)" :href="navigateUrl(next.shop)" target="_blank"
             rel="noopener" class="btn-primary">
            <Icon name="directions" size="20" /> {{ t('Navigate') }}
          </a>
          <RouterLink :to="`/outlet/${next.shop.name}`" class="ghost">{{ t('Open shop') }}</RouterLink>
        </div>
      </template>
      <p v-else class="muted">{{ t('Every shop on the route is done.') }}</p>
      <p v-if="error" class="err">{{ error }}</p>
    </div>
  </div>
</template>

<style scoped>
.routemap { position: fixed; inset: 0; z-index: 5; display: flex; flex-direction: column;
            background: var(--bg); }
.map { flex: 1; background: #eef0f2; }
/* Muted streets, the way delivery apps draw them: the route and the pins carry the colour. */
.map :deep(.leaflet-tile-pane) { filter: grayscale(0.7) brightness(1.06) contrast(0.92); }
.round { position: absolute; z-index: 1000; width: 48px; height: 48px; display: grid;
         place-items: center; border-radius: 50%; background: #fff; color: #111827;
         border: none; box-shadow: 0 2px 8px rgba(0, 0, 0, .25); }
.back { top: calc(12px + env(safe-area-inset-top, 0px)); left: 12px; }
.me { bottom: 230px; right: 14px; color: #dc2626; }
.card { position: relative; z-index: 1000; background: var(--surface); padding: 16px;
        padding-bottom: calc(16px + env(safe-area-inset-bottom, 0px));
        border-radius: 18px 18px 0 0; display: grid; gap: 6px; margin-top: -18px;
        box-shadow: 0 -4px 14px rgba(0, 0, 0, .14); }
.head { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; }
.who { display: grid; gap: 2px; min-width: 0; }
.eyebrow { font-size: 12px; color: var(--muted); font-weight: 700; text-transform: uppercase;
           letter-spacing: .04em; }
.name { font-size: 18px; overflow-wrap: anywhere; }
.eta { display: grid; text-align: right; flex-shrink: 0; }
.eta b { font-size: 20px; color: #16a34a; }
.eta span { font-size: 13px; color: var(--muted); }
.muted { color: var(--muted); font-size: 14px; margin: 0; }
.actions { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-top: 8px; }
.btn-primary, .ghost { display: flex; align-items: center; justify-content: center; gap: 6px;
                       min-height: 48px; border-radius: 10px; font-weight: 600;
                       text-decoration: none; }
.ghost { background: var(--surface); color: var(--primary); border: 1px solid var(--primary); }
.err { color: var(--crit); font-size: 13px; margin: 4px 0 0; }
:deep(.fm-pin) { background: none; border: none; }
:deep(.fm-eta) { background: #fff; border-radius: 8px; padding: 4px 8px; text-align: center;
                 box-shadow: 0 2px 6px rgba(0, 0, 0, .25); line-height: 1.15; white-space: nowrap;
                 display: grid; }
:deep(.fm-eta b) { color: #16a34a; font-size: 14px; }
:deep(.fm-eta span) { color: #111827; font-size: 11px; }
</style>
