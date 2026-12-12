<script setup>
// Today's route, read the way a delivery rider reads theirs (Stitch design, "Field Force
// High-Performance UI"): a full-screen muted street map, the rep as a red scooter on a blue halo,
// the road to the next shop in blue with "12 min away" on it, a dark pin on that shop and the
// rest of the day's shops as numbered pins. A bottom sheet in thumb reach names the next shop,
// shows how much of the day is done, and hands the turn-by-turn to Google Maps; dragged up it
// lists the whole route.
//
// OpenStreetMap tiles; the road comes from OSRM (lib/routing). With no signal the line falls
// back to a dotted straight one with an estimate, so the screen never goes blank at a counter.
import { ref, computed, onMounted, onUnmounted, watch, nextTick } from 'vue'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import { api } from '../api/client'
import { getMeta, setMeta } from '../db'
import * as visitStore from '../stores/visit'
import { nextStop, metresBetween } from '../lib/nearby'
import { riderHtml, destinationSvg, shopSvg, shopState, headingBetween, turnTowards, SHOP_COLOURS } from '../lib/mapIcons'
import { roadRoute, straightRoute, etaParts, midpoint, needsReroute } from '../lib/routing'
import Icon from '../components/Icon.vue'
import { t } from '../lib/i18n'

const box = ref(null)
const sheet = ref(null)
const beat = ref(null)
const done = ref([])
const loaded = ref(false)
const here = ref(null)
const route = ref(null)
const locationOff = ref(false)
const online = ref(navigator.onLine)
const expanded = ref(false)
const sheetHeight = ref(240)

const shops = computed(() => beat.value?.outlets || [])
const closedVisits = computed(() => done.value.filter((v) => v.state === 'closed'))
const visited = computed(() => new Set(closedVisits.value.map((v) => v.outlet)))
const next = computed(() => nextStop(shops.value, visited.value, here.value))
const hasPin = (s) => !!s && Number.isFinite(+s.latitude) && Number.isFinite(+s.longitude) &&
  !(+s.latitude === 0 && +s.longitude === 0)
const pinned = computed(() => shops.value.filter(hasPin))
const doneCount = computed(() => shops.value.filter((s) => visited.value.has(s.name)).length)
const percent = computed(() => shops.value.length ? Math.round(doneCount.value / shops.value.length * 100) : 0)
const ordered = computed(() => [...shops.value].sort((a, b) => (a.sequence || 0) - (b.sequence || 0)))

let map = null
let shopLayer = null
let routeLayer = null
let rider = null
let watchId = null
let fitted = false
let heading = null      // unwrapped degrees, so the turn animates the short way
let glideFrame = null
let routedFrom = null
let routedTo = null
let routing = false
let sheetObserver = null

// ---------------------------------------------------------------- words
function etaText(r) {
  const { hours, minutes } = etaParts(r.seconds)
  const text = hours ? t('{h} h {m} min', { h: hours, m: minutes }) : t('{n} min', { n: minutes })
  return r.road ? text : `~${text}`
}

function distanceText(metres) {
  return metres < 1000 ? t('{m} m', { m: Math.round(metres) }) : t('{km} km', { km: (metres / 1000).toFixed(1) })
}

function visitedAt(shop) {
  const v = closedVisits.value.find((x) => x.outlet === shop.name)
  const time = v?.checkInTime ? String(v.checkInTime).slice(11, 16) : ''
  return time ? t('Visited {time}', { time }) : t('Visited')
}

function rowState(shop) {
  return shopState(shop, visited.value, next.value?.shop?.name)
}

function rowLabel(shop) {
  return {
    visited: visitedAt(shop), next: t('Next'), pending: t('Pending approval'), todo: t('To visit'),
  }[rowState(shop)]
}

function rowDistance(shop) {
  if (!here.value || !hasPin(shop) || visited.value.has(shop.name)) return ''
  return distanceText(metresBetween(here.value, { latitude: +shop.latitude, longitude: +shop.longitude }))
}

function navigateUrl(shop) {
  return `https://www.google.com/maps/dir/?api=1&destination=${shop.latitude},${shop.longitude}&travelmode=driving`
}

function escape(text) {
  return String(text || '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]))
}

// ---------------------------------------------------------------- map drawing
// The sheet floats over the bottom of the map, so anything framed has to clear it.
function framePadding() {
  return { paddingTopLeft: [40, 70], paddingBottomRight: [40, sheetHeight.value + 30], maxZoom: 17 }
}

function drawShops() {
  if (!map) return
  shopLayer.clearLayers()
  const nextName = next.value?.shop?.name
  ordered.value.filter(hasPin).forEach((shop, i) => {
    const state = shopState(shop, visited.value, nextName)
    const icon = state === 'next'
      ? L.divIcon({ className: 'fm-pin', html: destinationSvg(), iconSize: [40, 52], iconAnchor: [20, 48] })
      : L.divIcon({ className: 'fm-pin', html: shopSvg(SHOP_COLOURS[state], String(shop.sequence || i + 1)),
                    iconSize: [34, 42], iconAnchor: [17, 41] })
    L.marker([+shop.latitude, +shop.longitude], { icon, zIndexOffset: state === 'next' ? 500 : 0 })
      .bindPopup(`<b>${escape(shop.outlet_name)}</b><br>${escape(rowLabel(shop))}` +
        `<br><a href="#/outlet/${encodeURIComponent(shop.name)}">${escape(t('Open shop'))}</a>`)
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
    L.polyline(r.points, { color: '#fff', weight: 9, opacity: 0.95, lineCap: 'round', lineJoin: 'round' })
      .addTo(routeLayer)
    L.polyline(r.points, { color: '#2563eb', weight: 5, lineCap: 'round', lineJoin: 'round' })
      .addTo(routeLayer)
  } else {
    L.polyline(r.points, { color: '#006c49', weight: 5, dashArray: '1 10', lineCap: 'round' })
      .addTo(routeLayer)
  }
  const mid = midpoint(r.points)
  if (mid) {
    L.marker(mid, {
      interactive: false,
      icon: L.divIcon({ className: 'fm-pin',
                        html: `<div class="fm-eta"><b>${escape(etaText(r))}</b><span>${escape(t('away'))}</span></div>`,
                        iconSize: [84, 48], iconAnchor: [42, 24] }),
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
  // The next stop may have changed while the road was being fetched (that call was skipped
  // because one was in flight). A rep standing still sends no new fix to retry it, so the line
  // would keep pointing at the old shop.
  if (map && next.value?.shop?.name && next.value.shop.name !== routedTo) reroute()
}

// Frame the rider and the next shop together, once; after that the rep's own panning wins
// until they press recentre.
function fit() {
  if (!map || fitted) return
  const target = next.value?.shop
  const points = []
  if (here.value) points.push([here.value.latitude, here.value.longitude])
  if (hasPin(target)) points.push([+target.latitude, +target.longitude])
  if (route.value) points.push(...route.value.points)
  if (points.length < 2) points.push(...pinned.value.map((s) => [+s.latitude, +s.longitude]))
  if (!points.length) return
  map.fitBounds(points, framePadding())
  fitted = !!here.value && hasPin(target)
}

function recentre() {
  fitted = false
  fit()
}

function wholeRoute() {
  const points = pinned.value.map((s) => [+s.latitude, +s.longitude])
  if (here.value) points.push([here.value.latitude, here.value.longitude])
  if (points.length) map.fitBounds(points, framePadding())
}

function focusShop(shop) {
  expanded.value = false
  if (hasPin(shop)) map.setView([+shop.latitude, +shop.longitude], 17)
}

// ---------------------------------------------------------------- the rider
// Seen from above and turned to face the road, the way a ride app shows its vehicle. The phone's
// own compass heading is used while moving (it is what the GPS chip measured); standing still it
// reads nothing useful, so the heading then comes from the last real move and otherwise stays.
function riderIcon() {
  return L.divIcon({ className: 'fm-pin', html: riderHtml(heading || 0),
                     iconSize: [48, 48], iconAnchor: [24, 24] })
}

function turnRider(target) {
  if (target == null || !Number.isFinite(target)) return
  heading = turnTowards(heading, target)
  const body = rider?.getElement?.()?.querySelector('.fm-rider-body')
  if (body) body.style.transform = `rotate(${heading}deg)`
}

// Glide to the new fix rather than jump: a fix a second apart is a few metres, and a marker that
// hops every second reads as a glitch, not a ride.
function glideRider(to) {
  cancelAnimationFrame(glideFrame)
  const from = rider.getLatLng()
  const far = Math.abs(from.lat - to[0]) + Math.abs(from.lng - to[1]) > 0.02
  if (far || document.visibilityState !== 'visible') { rider.setLatLng(to); return }
  const t0 = performance.now()
  const step = (now) => {
    const k = Math.min(1, (now - t0) / 800)
    rider.setLatLng([from.lat + (to[0] - from.lat) * k, from.lng + (to[1] - from.lng) * k])
    if (k < 1) glideFrame = requestAnimationFrame(step)
  }
  glideFrame = requestAnimationFrame(step)
}

function placeRider(pos) {
  if (!map) return
  locationOff.value = false
  const prev = here.value
  here.value = { latitude: pos.coords.latitude, longitude: pos.coords.longitude,
                 accuracy: Math.round(pos.coords.accuracy) }
  const c = pos.coords
  const moving = Number.isFinite(c.heading) && c.heading !== null && (c.speed ?? 0) > 1
  const target = moving ? c.heading : headingBetween(prev, here.value, null)
  const at = [here.value.latitude, here.value.longitude]
  if (!rider) {
    if (target != null) heading = target
    rider = L.marker(at, { icon: riderIcon(), zIndexOffset: 1000, interactive: false }).addTo(map)
  } else {
    glideRider(at)
    turnRider(target)
  }
  reroute()
}

function watchLocation() {
  if (!navigator.geolocation) {
    locationOff.value = true
    return
  }
  if (watchId !== null) navigator.geolocation.clearWatch(watchId)
  watchId = navigator.geolocation.watchPosition(placeRider, (err) => {
    // Denied or switched off: say so plainly. A timeout on a weak fix is not "off".
    if (err.code === 1 || err.code === 2) locationOff.value = true
  }, { enableHighAccuracy: true, maximumAge: 10000, timeout: 20000 })
}

// ---------------------------------------------------------------- the sheet
let dragFrom = null
function sheetDown(e) {
  dragFrom = e.clientY
  // Keep the finger's events on the handle even when it slides off it mid-drag; otherwise the
  // release lands elsewhere, dragFrom goes stale, and the next tap reads as a drag.
  e.currentTarget.setPointerCapture?.(e.pointerId)
}
function sheetCancel() { dragFrom = null }
function sheetUp(e) {
  if (dragFrom === null) return
  const dy = e.clientY - dragFrom
  dragFrom = null
  if (Math.abs(dy) < 8) expanded.value = !expanded.value
  else expanded.value = dy < 0
}

// ---------------------------------------------------------------- data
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
  loaded.value = true
}

function goOnline() { online.value = true }
function goOffline() { online.value = false }

onMounted(async () => {
  window.addEventListener('online', goOnline)
  window.addEventListener('offline', goOffline)
  map = L.map(box.value, { zoomControl: false, attributionControl: false }).setView([22.5, 79], 5)
  L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 19 }).addTo(map)
  L.control.attribution({ position: 'topright', prefix: false })
    .addAttribution('&copy; OpenStreetMap contributors').addTo(map)
  shopLayer = L.layerGroup().addTo(map)
  routeLayer = L.layerGroup().addTo(map)

  await nextTick()
  if (window.ResizeObserver && sheet.value) {
    sheetObserver = new ResizeObserver(() => {
      if (!expanded.value) sheetHeight.value = sheet.value.offsetHeight
    })
    sheetObserver.observe(sheet.value)
  }

  watchLocation()
  await load()
  drawShops()
})

watch([shops, visited, () => next.value?.shop?.name], () => {
  drawShops()
  reroute()
})

onUnmounted(() => {
  window.removeEventListener('online', goOnline)
  window.removeEventListener('offline', goOffline)
  if (sheetObserver) sheetObserver.disconnect()
  cancelAnimationFrame(glideFrame)
  if (watchId !== null) navigator.geolocation.clearWatch(watchId)
  if (map) map.remove()
  map = null
})
</script>

<template>
  <div class="routemap">
    <header class="strip" :class="online ? 'on' : 'off'" role="status">
      <span class="dot"></span>{{ online ? t('Online') : t('Offline - saved on phone') }}
    </header>

    <div class="stage">
      <div ref="box" class="map"></div>

      <RouterLink to="/" class="round back" :aria-label="t('Back')">
        <Icon name="back" size="24" />
      </RouterLink>

      <div v-if="locationOff" class="banner">
        <Icon name="pin" size="22" />
        <span>{{ t('Turn on location to see where you are') }}</span>
        <button type="button" @click="watchLocation">{{ t('Turn on') }}</button>
      </div>

      <div v-show="!expanded" class="controls" :style="{ bottom: `${sheetHeight + 16}px` }">
        <button type="button" class="round" :aria-label="t('Show whole route')" @click="wholeRoute">
          <svg viewBox="0 0 24 24" width="24" height="24" aria-hidden="true">
            <path d="M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5M4 4l6 6M20 4l-6 6M20 20l-6-6M4 20l6-6"
                  fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>
          </svg>
        </button>
        <button v-if="here" type="button" class="round me" :aria-label="t('Recentre on me')" @click="recentre">
          <svg viewBox="0 0 24 24" width="24" height="24" aria-hidden="true">
            <circle cx="12" cy="12" r="7" fill="none" stroke="currentColor" stroke-width="2"/>
            <circle cx="12" cy="12" r="3" fill="currentColor"/>
            <path d="M12 1v4M12 19v4M1 12h4M19 12h4" stroke="currentColor" stroke-width="2"/>
          </svg>
        </button>
      </div>

      <section ref="sheet" class="sheet" :class="{ open: expanded }">
        <button type="button" class="grab" :aria-label="t('Today\'s route')"
                @pointerdown="sheetDown" @pointerup="sheetUp" @pointercancel="sheetCancel">
          <span></span>
        </button>

        <!-- No route today -->
        <div v-if="loaded && !shops.length" class="state">
          <div class="state-icon"><Icon name="directions" size="28" /></div>
          <b>{{ t('No route planned for today') }}</b>
          <RouterLink to="/beats" class="btn-outline">{{ t('My routes') }}</RouterLink>
        </div>

        <!-- Every shop done -->
        <div v-else-if="loaded && !next" class="state">
          <div class="state-icon ok">
            <svg viewBox="0 0 24 24" width="32" height="32" aria-hidden="true">
              <path d="m5 12.5 4.5 4.5L19 7.5" fill="none" stroke="currentColor" stroke-width="3"
                    stroke-linecap="round" stroke-linejoin="round"/>
            </svg>
          </div>
          <b>{{ t("Every shop on today's route is done") }}</b>
          <RouterLink to="/day/end" class="btn-blue">{{ t('End day') }}</RouterLink>
        </div>

        <template v-else-if="next">
          <div class="head">
            <div class="who">
              <span class="eyebrow">{{ t('Next stop') }}</span>
              <h1 class="name">{{ next.shop.outlet_name }}</h1>
            </div>
            <div v-if="route" class="eta">
              <b>{{ etaText(route) }}</b>
              <span>{{ distanceText(route.metres) }}</span>
            </div>
          </div>

          <p v-if="route && !route.road" class="estimate">{{ t('Estimated - no road data') }}</p>

          <div class="progress">
            <div class="progress-label">
              <span>{{ t('{done} of {total} shops done', { done: doneCount, total: shops.length }) }}</span>
              <b>{{ percent }}%</b>
            </div>
            <div class="bar"><i :style="{ width: `${percent}%` }"></i></div>
          </div>

          <div class="actions">
            <a v-if="hasPin(next.shop)" :href="navigateUrl(next.shop)" target="_blank" rel="noopener"
               class="btn-blue">
              <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true">
                <path d="M12 2 4.5 20.3l.7.7L12 18l6.8 3 .7-.7Z" fill="currentColor"/>
              </svg>
              {{ t('Navigate') }}
            </a>
            <RouterLink :to="{ name: 'visit-start', params: { name: next.shop.name } }" class="btn-outline"
                        :class="{ wide: !hasPin(next.shop) }">
              {{ t('Start visit') }}
            </RouterLink>
          </div>
        </template>

        <div v-if="expanded && shops.length" class="list">
          <h2>{{ t("Today's route") }}</h2>
          <button v-for="(shop, i) in ordered" :key="shop.name" type="button" class="row"
                  :class="rowState(shop)" @click="focusShop(shop)">
            <span class="num" :style="{ background: SHOP_COLOURS[rowState(shop)] }">
              <template v-if="rowState(shop) === 'visited'">&#10003;</template>
              <template v-else>{{ shop.sequence || i + 1 }}</template>
            </span>
            <span class="row-main">
              <b>{{ shop.outlet_name }}</b>
              <span class="chip" :class="rowState(shop)">{{ rowLabel(shop) }}</span>
            </span>
            <span class="row-dist">{{ rowDistance(shop) }}</span>
          </button>
        </div>
      </section>
    </div>
  </div>
</template>

<style scoped>
.routemap { position: fixed; inset: 0; z-index: 5; display: flex; flex-direction: column;
            background: #faf8ff; font-family: Inter, system-ui, sans-serif; color: #131b2e; }

.strip { flex: none; display: flex; align-items: center; justify-content: center; gap: 6px;
         min-height: 24px; padding-top: env(safe-area-inset-top, 0px); font-size: 13px;
         font-weight: 600; color: #fff; }
.strip.on { background: #006c49; }
.strip.off { background: #996100; }
.strip .dot { width: 8px; height: 8px; border-radius: 50%; background: #6ffbbe; }
.strip.off .dot { background: #ffddb8; }
.strip.on .dot { animation: pulse 1.8s ease-in-out infinite; }
@keyframes pulse { 0%, 100% { opacity: 1; } 50% { opacity: .4; } }

.stage { position: relative; flex: 1; overflow: hidden; }
.map { position: absolute; inset: 0; background: #eef0f2; }
/* Muted streets, so the route and the pins carry the colour - and read in bright sun. */
.map :deep(.leaflet-tile-pane) { filter: grayscale(1) brightness(1.04) contrast(.9); opacity: .92; }
.map :deep(.leaflet-control-attribution) { font-size: 10px; margin-top: 4px; }

.round { position: absolute; z-index: 1000; width: 48px; height: 48px; display: grid;
         place-items: center; border-radius: 50%; background: #fff; color: #131b2e; border: 0;
         box-shadow: 0 4px 12px rgba(0, 0, 0, .18); }
.round:active { transform: scale(.95); }
.back { top: 16px; left: 16px; }
.controls { position: absolute; right: 16px; z-index: 1000; display: flex; flex-direction: column;
            gap: 12px; }
.controls .round { position: static; }
.me { color: #ba1a1a; }

.banner { position: absolute; z-index: 1000; top: 76px; left: 16px; right: 16px; background: #fff;
          border-radius: 12px; padding: 12px 12px 12px 16px; display: flex; align-items: center;
          gap: 10px; box-shadow: 0 4px 12px rgba(0, 0, 0, .15); color: #996100; }
.banner span { flex: 1; color: #131b2e; font-size: 14px; font-weight: 600; }
.banner button { min-height: 44px; padding: 0 16px; border: 0; border-radius: 8px;
                 background: #2563eb; color: #fff; font-weight: 600; }

.sheet { position: absolute; left: 0; right: 0; bottom: 0; z-index: 1001; background: #fff;
         border-radius: 20px 20px 0 0; box-shadow: 0 -4px 20px rgba(0, 0, 0, .12);
         padding: 4px 16px calc(20px + env(safe-area-inset-bottom, 0px));
         display: flex; flex-direction: column; gap: 12px; max-height: 75%; }
.sheet.open { overflow-y: auto; }
.grab { align-self: stretch; height: 24px; border: 0; background: none; display: grid;
        place-items: center; touch-action: none; cursor: grab; }
.grab span { width: 40px; height: 4px; border-radius: 999px; background: #c3c6d7; }

.head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; }
.who { flex: 1; min-width: 0; }
.eyebrow { display: block; font-size: 14px; font-weight: 600; letter-spacing: .08em;
           text-transform: uppercase; color: #434655; margin-bottom: 2px; }
.name { font-size: 20px; line-height: 28px; font-weight: 700; letter-spacing: -.01em; margin: 0;
        overflow-wrap: anywhere; }
.eta { display: flex; flex-direction: column; align-items: flex-end; flex: none; }
.eta b { font-size: 24px; line-height: 1; font-weight: 700; color: #006c49; letter-spacing: -.02em; }
.eta span { font-size: 14px; color: #434655; margin-top: 6px; }
.estimate { margin: -4px 0 0; font-size: 13px; font-weight: 600; color: #996100; }

.progress { display: flex; flex-direction: column; gap: 6px; }
.progress-label { display: flex; justify-content: space-between; font-size: 14px; color: #434655;
                  font-weight: 500; }
.progress-label b { color: #004ac6; font-weight: 600; }
.bar { height: 8px; border-radius: 999px; background: #e2e7ff; overflow: hidden; }
.bar i { display: block; height: 100%; background: #006c49; border-radius: 999px;
         transition: width .3s ease; }

.actions { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-top: 4px; }
.btn-blue, .btn-outline { min-height: 52px; border-radius: 12px; display: flex; align-items: center;
                          justify-content: center; gap: 8px; font-size: 14px; font-weight: 600;
                          letter-spacing: .05em; text-decoration: none; }
.btn-blue:active, .btn-outline:active { transform: scale(.97); }
.btn-blue { background: #2563eb; color: #fff; box-shadow: 0 1px 2px rgba(0, 0, 0, .1); }
.btn-outline { background: #fff; color: #131b2e; border: 1px solid #737686; }
.btn-outline.wide { grid-column: 1 / -1; }

.state { display: flex; flex-direction: column; align-items: center; text-align: center; gap: 12px;
         padding: 8px 0 4px; }
.state b { font-size: 18px; line-height: 24px; }
.state .btn-blue, .state .btn-outline { align-self: stretch; }
.state-icon { width: 56px; height: 56px; border-radius: 50%; display: grid; place-items: center;
              background: #eaedff; color: #004ac6; }
.state-icon.ok { background: #6cf8bb; color: #002113; }

.list { display: flex; flex-direction: column; border-top: 1px solid #e2e7ff; padding-top: 12px; }
.list h2 { font-size: 16px; font-weight: 600; margin: 0 0 8px; }
.row { display: flex; align-items: center; gap: 12px; min-height: 60px; padding: 8px 8px 8px 12px;
       border: 0; border-left: 4px solid transparent; background: none; text-align: left;
       border-bottom: 1px solid #f2f3ff; color: inherit; font: inherit; }
.row.next { border-left-color: #2563eb; background: #f2f3ff; border-radius: 0 8px 8px 0; }
.row.visited { opacity: .6; }
.num { width: 32px; height: 32px; border-radius: 50%; flex: none; display: grid; place-items: center;
       color: #fff; font-weight: 700; font-size: 14px; }
.row-main { flex: 1; min-width: 0; display: flex; flex-direction: column; align-items: flex-start; gap: 4px; }
.row-main b { font-size: 15px; font-weight: 600; overflow-wrap: anywhere; }
.chip { font-size: 12px; font-weight: 600; padding: 2px 10px; border-radius: 999px; }
.chip.visited { background: #dcfce7; color: #005236; }
.chip.next { background: #dbe1ff; color: #003ea8; }
.chip.pending { background: #ffddb8; color: #653e00; }
.chip.todo { background: #eaedff; color: #434655; }
.row-dist { flex: none; font-size: 13px; color: #434655; font-variant-numeric: tabular-nums; }

:deep(.fm-pin) { background: none; border: none; }
/* The rep: a rider seen from above, no badge, turned to face the road, over a pulsing blue halo -
   the "you are here" of a ride app. Same drawing as the manager's Live Map. */
:deep(.fm-rider) { position: relative; width: 48px; height: 48px; display: grid; place-items: center; }
:deep(.fm-rider-halo) { position: absolute; left: 50%; top: 50%; width: 26px; height: 26px; margin: -13px 0 0 -13px;
                        border-radius: 50%; background: #2563eb; opacity: .5;
                        animation: fm-rider-ping 1.8s ease-out infinite; }
@keyframes fm-rider-ping { 0% { transform: scale(.7); opacity: .55; } 80%, 100% { transform: scale(2.2); opacity: 0; } }
:deep(.fm-rider-body) { position: relative; width: 22px; height: 37px; transition: transform .45s ease;
                        filter: drop-shadow(0 1px 1.5px rgba(15, 23, 42, .35)); }
:deep(.fm-rider-body svg) { display: block; }
:deep(.fm-eta) { background: #fff; border-radius: 12px; padding: 6px 12px; text-align: center;
                 box-shadow: 0 4px 12px rgba(0, 0, 0, .18); border: 1px solid rgba(195, 198, 215, .4);
                 line-height: 1.2; white-space: nowrap; display: flex; flex-direction: column;
                 align-items: center; }
:deep(.fm-eta b) { color: #006c49; font-size: 16px; font-weight: 700; }
:deep(.fm-eta span) { color: #131b2e; font-size: 14px; }
</style>
