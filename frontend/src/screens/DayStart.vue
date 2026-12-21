<script setup>
import { ref, computed, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { ApiError } from '../api/client'
import { getPosition } from '../lib/geo'
import { compress } from '../lib/image'
import { stampFor, territoryPlace } from '../lib/photoStamp'
import { verifySelfie, warmUp as warmFaceCheck, noteFor, RETAKES_BEFORE_OVERRIDE } from '../lib/faceGate'
import { getMeta } from '../db'
import * as dayStore from '../stores/day'
import * as role from '../stores/role'
import { t } from '../lib/i18n'
import Icon from '../components/Icon.vue'
import BottomSheet from '../components/BottomSheet.vue'

const router = useRouter()
const fix = ref(null)
const selfie = ref(null)
const selfieKb = ref(0)
const selfieAt = ref(null)
const odometer = ref('')
const odoPhoto = ref(null)         // the picture of the odometer; it travels with the reading
const odoPhotoKb = ref(0)
const busy = ref(false)
const locating = ref(false)
const error = ref('')
const requireSelfie = ref(true)

// The face check on the selfie. It only ever asks - see lib/faceGate.js - so none of this can stand
// between a rep and Start day except the detector saying, twice, that the photo has no single face.
const checking = ref(false)
const faceNote = ref('')          // what the server is told: Passed / Unchecked / Overridden / nothing
const faceProblem = ref('')       // why the photo was not taken, in words the rep can act on
const faceFails = ref(0)          // retakes that failed in a row
const candidate = ref(null)       // the last photo that failed, kept so "use anyway" has one to use
const canOverride = computed(() => faceFails.value >= RETAKES_BEFORE_OVERRIDE && !!candidate.value)

const planned = dayStore.plannedToday

const today = computed(() =>
  new Date().toLocaleDateString('en-IN', { weekday: 'short', day: 'numeric', month: 'short' })
)

const duration = computed(() => {
  const mins = planned.value?.estimated_duration_min
  if (!mins) return null
  const h = Math.floor(mins / 60)
  return h ? `${h}h ${mins % 60}m` : `${mins}m`
})

// What still stands between the rep and Start day, in the words the popup shows. The odometer is
// optional, but its reading and its photo are a pair: one without the other is not accepted.
// `key` is the element the rep is sent to.
const reading = computed(() => String(odometer.value).trim())
const missing = computed(() => {
  const out = []
  if (!fix.value) out.push({ key: 'need-location', text: t('Your location is not captured. Tap the location box.') })
  if (requireSelfie.value && !selfie.value) {
    out.push({ key: 'need-photo', text: t('The start-of-day photo is not taken. Tap the photo box.') })
  }
  if (reading.value && !odoPhoto.value) {
    out.push({ key: 'need-odometer', text: t('Odometer: add a photo of the reading.') })
  } else if (!reading.value && odoPhoto.value) {
    out.push({ key: 'need-odometer', text: t('Odometer: type the reading shown in the photo.') })
  }
  return out
})
const ready = computed(() => missing.value.length === 0)

// Set the first time the rep taps Start day with something missing. Until then the boxes that are
// needed are marked amber; after it they turn red, so the thing they skipped is the thing that stands out.
const tried = ref(false)
const popup = ref(false)
const bad = (key) => tried.value && missing.value.some((m) => m.key === key)
const needs = (key) => missing.value.some((m) => m.key === key)

function closePopup() {
  popup.value = false
  // Take them to the first thing that is missing; the screen is tall enough to scroll.
  const first = missing.value[0]
  if (first) document.getElementById(first.key)?.scrollIntoView({ behavior: 'smooth', block: 'center' })
}

onMounted(async () => {
  const settings = (await getMeta('profile'))?.settings || {}
  // The server sends a JSON boolean, not 0/1. Comparing against 0 made this always true -
  // `false !== 0` - so a site that switched the selfie off still forced one, and told the
  // rep it was required while the server would have accepted the day without it.
  requireSelfie.value = settings.require_day_start_selfie !== false
  // Fetch and start the detector while the rep is still getting a location fix, so the check is
  // quick when the photo arrives. With no signal and nothing kept from an earlier day this simply
  // fails, quietly, and the photo is taken unchecked.
  warmFaceCheck(settings)
  await dayStore.refresh().catch(() => {})
  // Ask for the fix straight away. It is needed either way, and the permission prompt is
  // better answered while the rep is looking at the screen than after they tap Start.
  locate()
})

async function locate() {
  error.value = ''
  locating.value = true
  try {
    fix.value = await getPosition()
  } catch (e) {
    error.value = e.message
  } finally {
    locating.value = false
  }
}

async function onSelfie(event) {
  // Held now: by the time the photo has been looked at, the event has finished and `target` may
  // no longer point at the input.
  const input = event.target
  const file = input.files?.[0]
  if (!file) return
  error.value = ''
  faceProblem.value = ''
  try {
    const settings = (await getMeta('profile'))?.settings || {}
    // Looked at before it is shrunk and stamped: the stamp is written over the bottom of the
    // picture, and the detector should see the face as the camera took it.
    checking.value = true
    const verdict = await verifySelfie(file, settings)
    checking.value = false
    const out = await compress(file, {
      maxKb: settings.photo_max_kb || 120,
      maxPx: settings.photo_max_dimension_px || 1280,
      // Where and when, burned into the picture: the territory, the exact fix, the time, the rep.
      stamp: await stampFor({ fix: fix.value, place: await territoryPlace() }),
    })
    if (verdict.status === 'failed') {
      // Not a usable selfie. Kept aside rather than thrown away: after two tries the rep may use
      // it anyway, and a face detector is wrong in a dim yard before sunrise more often than a
      // person is.
      faceFails.value += 1
      candidate.value = out
      selfie.value = null
      faceNote.value = ''
      faceProblem.value = problemFor(verdict)
      return
    }
    faceFails.value = 0
    candidate.value = null
    faceNote.value = noteFor(verdict.status) || ''
    takeSelfie(out)
  } catch {
    error.value = t('Could not read that photo. Try taking it again.')
  } finally {
    checking.value = false
    input.value = ''
  }
}

function takeSelfie(out) {
  selfie.value = out.dataUrl
  selfieKb.value = out.kb
  selfieAt.value = new Date().toLocaleTimeString('en-IN',
    { hour: '2-digit', minute: '2-digit' })
}

function problemFor(verdict) {
  if (verdict.code === 'many_faces') {
    return t('{n} faces found. Only you should be in the photo. Take it again.', { n: verdict.faces })
  }
  if (verdict.code === 'too_small') {
    return t('Your face is too small in the photo. Come closer to the camera.')
  }
  return t('No face found. Face the camera in good light and take the photo again.')
}

/** After two failed tries: the rep says the photo is fine, and the day records that they did. */
function useAnyway() {
  if (!candidate.value) return
  takeSelfie(candidate.value)
  faceNote.value = noteFor('failed', { overridden: true })
  faceProblem.value = ''
  candidate.value = null
}

async function onOdoPhoto(event) {
  const input = event.target
  const file = input.files?.[0]
  if (!file) return
  error.value = ''
  try {
    const settings = (await getMeta('profile'))?.settings || {}
    const out = await compress(file, {
      maxKb: settings.photo_max_kb || 120,
      maxPx: settings.photo_max_dimension_px || 1280,
      stamp: await stampFor({ fix: fix.value, place: await territoryPlace() }),
    })
    odoPhoto.value = out.dataUrl
    odoPhotoKb.value = out.kb
  } catch {
    error.value = t('Could not read that photo. Try taking it again.')
  } finally {
    input.value = ''
  }
}

async function begin() {
  error.value = ''
  // The button is live even when something is missing: a button that is dead says nothing, and the
  // rep reads it as the app being broken. Tapping it says exactly what is left.
  if (!ready.value) {
    tried.value = true
    popup.value = true
    return
  }
  // "14,250" and "14 250" are how people write it; neither is a number to the browser.
  const km = reading.value ? Number(reading.value.replace(/[,\s]/g, '')) : null
  if (km !== null && !Number.isFinite(km)) {
    return (error.value = t('The odometer reading must be a number, like 14250.'))
  }
  busy.value = true
  try {
    await dayStore.start({
      ...fix.value,
      selfie: selfie.value,
      selfie_face_check: faceNote.value || undefined,
      odometer_start: km,
      odometer_start_photo: odoPhoto.value || undefined,
    })
    // Home, which is Today for a rep and the Team board for a manager who starts a market day.
    router.replace(role.homeRoute.value)
  } catch (e) {
    error.value = e instanceof ApiError
      ? e.message
      : t('Could not start your day. Try again in a moment.')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="wrap screen">
    <div class="top">
      <div class="head">
        <div>
          <span class="eyebrow">{{ t("Today's assignment") }}</span>
          <h2>{{ planned?.beat_name || planned?.beat || t('No route planned') }}</h2>
        </div>
        <span class="date tnum">{{ today }}</span>
      </div>

      <!-- Location. Not optional: a day that starts nowhere cannot be checked against
           anything the rep does afterwards. -->
      <button id="need-location" type="button" class="tile"
              :class="{ done: fix, need: needs('need-location'), bad: bad('need-location') }"
              :disabled="locating" @click="locate">
        <span class="badge"><Icon :name="fix ? 'check' : 'pin'" size="22" /></span>
        <span class="tile-text">
          <b v-if="locating">{{ t('Getting a fix…') }}</b>
          <b v-else-if="fix" class="tnum">
            {{ t('Location captured · ±{m} m', { m: fix.accuracy_m }) }}
          </b>
          <b v-else>{{ t('Capture your location') }}</b>
          <span class="muted tnum" v-if="fix">
            {{ fix.latitude }}, {{ fix.longitude }} · {{ fix.location_provider }}
          </span>
          <span class="muted" v-else-if="!locating">{{ t('Tap to try again') }}</span>
        </span>
        <Icon v-if="fix" name="refresh" size="20" class="go" />
        <span v-else-if="!locating" class="req">{{ t('Required') }}</span>
      </button>

      <label id="need-photo" class="tile"
             :class="{ done: selfie, need: needs('need-photo'), bad: bad('need-photo') }">
        <span class="badge"><Icon :name="selfie ? 'check' : 'camera'" size="22" /></span>
        <span class="tile-text">
          <b v-if="selfie" class="tnum">
            {{ t('Photo taken · {kb} KB', { kb: selfieKb }) }}
          </b>
          <b v-else>{{ t('Take the start-of-day photo') }}</b>
          <span class="muted tnum" v-if="selfie">
            {{ t('Taken at {at} · tap to retake', { at: selfieAt }) }}
          </span>
          <span class="muted" v-else>{{ requireSelfie ? t('Tap to open the camera') : t('Optional') }}</span>
        </span>
        <span v-if="!selfie && requireSelfie" class="req">{{ t('Required') }}</span>
        <input type="file" accept="image/*" capture="user" hidden @change="onSelfie" />
      </label>

      <p v-if="checking" class="muted checking" role="status">{{ t('Checking the photo…') }}</p>
      <div v-if="faceProblem" class="card face-problem" role="alert">
        <p>{{ faceProblem }}</p>
        <button v-if="canOverride" type="button" class="anyway" @click="useAnyway">
          {{ t('Use this photo anyway') }}
        </button>
      </div>

      <!-- The reading and the picture of it, side by side so the pair takes one row of screen. -->
      <div id="need-odometer" class="card" :class="{ need: needs('need-odometer'), bad: bad('need-odometer') }">
        <div class="odo-grid">
          <div class="odo-reading">
            <label class="lbl" for="odo">
              {{ t('Odometer reading') }} <span class="muted">{{ t('(optional)') }}</span>
            </label>
            <div class="odo">
              <input id="odo" v-model="odometer" inputmode="numeric" class="tnum"
                     :placeholder="t('e.g. 14250')" />
              <span class="unit">km</span>
            </div>
          </div>
          <label class="odo-photo" :class="{ done: odoPhoto }">
            <img v-if="odoPhoto" :src="odoPhoto" :alt="t('Odometer photo')" />
            <Icon v-else name="camera" size="24" />
            <span>{{ odoPhoto ? t('Retake') : t('Odometer photo') }}</span>
            <input type="file" accept="image/*" capture="environment" hidden @change="onOdoPhoto" />
          </label>
        </div>
        <p class="muted hint">{{ t('Reading and photo go together.') }}</p>
      </div>

      <!-- What the day asks of them, before they commit to it. Only what the route
           actually records - a made-up estimate is worse than none. -->
      <div class="card" v-if="planned?.beat">
        <div class="row">
          <b>{{ t("Today's route") }}</b>
          <span class="pill tnum" v-if="planned.outlet_count">
            {{ planned.outlet_count }} shops
          </span>
        </div>
        <div class="facts">
          <div class="fact" v-if="planned.outlet_count">
            <Icon name="store" size="20" />
            <span>
              <span class="muted">{{ t('Shops planned') }}</span>
              <b class="tnum">{{ planned.outlet_count }}</b>
            </span>
          </div>
          <div class="fact" v-if="planned.estimated_travel_km">
            <Icon name="directions" size="20" />
            <span>
              <span class="muted">{{ t('Route distance') }}</span>
              <b class="tnum">about {{ planned.estimated_travel_km }} km</b>
            </span>
          </div>
          <div class="fact" v-if="duration">
            <Icon name="refresh" size="20" />
            <span>
              <span class="muted">{{ t('Expected time') }}</span>
              <b class="tnum">about {{ duration }}</b>
            </span>
          </div>
        </div>
      </div>

      <p v-if="error" class="err" role="alert"><Icon name="alert" size="18" /> {{ error }}</p>
    </div>

    <div class="bottom">
      <button class="btn-primary" :class="{ waiting: !ready }" :disabled="busy" @click="begin">
        {{ busy ? t('Starting…') : t('Start day') }}
      </button>
      <p class="muted foot" v-if="!ready && !busy">
        {{ missing[0].key === 'need-location' ? t('Capture your location to continue.')
           : missing[0].key === 'need-photo' ? t('Take the photo to continue.')
           : t('Finish the odometer photo and reading to continue.') }}
      </p>
      <p class="muted foot" v-else>
        {{ t('Your location is recorded through the day and stops when you finish.') }}
      </p>
    </div>

    <!-- What is missing, said out loud. A sheet from the bottom like the rest of the app, with one
         button, so there is nothing to misread. -->
    <BottomSheet v-if="popup" :title="t('You cannot start yet')" @close="closePopup">
      <p class="pop-lead">{{ t('Please do these first:') }}</p>
      <ul class="pop-list">
        <li v-for="m in missing" :key="m.key"><Icon name="alert" size="20" /> <span>{{ m.text }}</span></li>
      </ul>
      <button type="button" class="btn-primary" @click="closePopup">{{ t('OK, I will do it') }}</button>
    </BottomSheet>
  </div>
</template>

<style scoped>
.screen { display: flex; flex-direction: column; min-height: 100%; }
.top { flex: 1; display: grid; gap: 12px; align-content: start; }
.head { display: flex; justify-content: space-between; align-items: flex-start; gap: 10px;
        margin: 8px 0 4px; }
.eyebrow { display: block; font-size: 14px; font-weight: 700; letter-spacing: 0.05em;
           text-transform: uppercase; color: var(--muted); }
h2 { margin: 2px 0 0; font-size: 20px; overflow-wrap: anywhere; }
.date { flex: none; font-size: 14px; font-weight: 600; color: var(--primary);
        background: var(--primary-soft); border-radius: 4px; padding: 6px 10px; }
.muted { color: var(--muted); font-size: 14px; font-weight: 400; }

.tile { display: flex; align-items: center; gap: 12px; width: 100%; text-align: left;
        padding: 12px; min-height: 72px; background: var(--surface);
        border: 1px solid var(--line); border-radius: 6px; cursor: pointer; }
.tile.done { border-color: var(--ok); background: var(--ok-soft); }
.tile-text { flex: 1; display: grid; gap: 2px; min-width: 0; }
.tile-text b { overflow-wrap: anywhere; }
.badge { width: 44px; height: 44px; flex: none; display: grid; place-items: center;
         border-radius: 6px; background: var(--primary-soft); color: var(--primary); }
.tile.done .badge { background: var(--ok); color: var(--surface); }
.go { color: var(--muted); flex: none; }

/* Needed and not done yet: amber. Tapped Start day without it: red, and it shakes once. Both
   leave the 'done' green alone, so a finished box never looks like a problem. */
.need { border: 2px solid var(--warn); background: var(--warn-soft); }
.need .badge { background: var(--warn); color: var(--surface); }
.bad { border-color: var(--crit); background: var(--crit-soft); animation: nudge .4s; }
.bad .badge { background: var(--crit); color: var(--surface); }
.req { flex: none; align-self: flex-start; font-size: 12px; font-weight: 700; letter-spacing: .04em;
       text-transform: uppercase; padding: 3px 8px; border-radius: 4px;
       background: var(--warn); color: var(--surface); }
.bad .req { background: var(--crit); }
@keyframes nudge { 25% { transform: translateX(-6px); } 75% { transform: translateX(6px); } }
@media (prefers-reduced-motion: reduce) { .bad { animation: none; } }

.card { background: var(--surface); border: 1px solid var(--line); border-radius: 6px;
        padding: 14px; }
.lbl { display: block; font-weight: 600; font-size: 16px; margin-bottom: 6px; }
.odo { position: relative; display: flex; align-items: center; }
.odo input { padding-right: 52px; }
.unit { position: absolute; right: 14px; font-weight: 700; color: var(--muted);
        pointer-events: none; }
.hint { margin: 6px 0 0; }
/* Reading on the left, its picture on the right. Fixed width on the picture so a long number never
   squeezes it, and the reading takes whatever is left. */
.odo-grid { display: grid; grid-template-columns: 1fr 104px; gap: 12px; align-items: end; }
.odo-reading { min-width: 0; }
.odo-photo { display: grid; place-items: center; gap: 2px; align-content: center; height: 72px;
             border: 1px dashed var(--primary); border-radius: 6px; color: var(--primary);
             background: var(--primary-soft); font-size: 13px; font-weight: 600; cursor: pointer;
             text-align: center; overflow: hidden; position: relative; }
.odo-photo.done { border: 1px solid var(--ok); }
.odo-photo img { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; }
.odo-photo.done span { position: relative; z-index: 1; margin-top: 46px; padding: 1px 6px;
                       background: rgba(0, 0, 0, .55); color: #fff; border-radius: 3px; }
.pop-lead { margin: 0; font-weight: 600; }
.pop-list { margin: 0; padding: 0; list-style: none; display: grid; gap: 10px; }
.pop-list li { display: flex; align-items: flex-start; gap: 8px; padding: 10px 12px;
               border-radius: 6px; background: var(--crit-soft); color: var(--crit); }
.pop-list li :deep(svg) { flex: none; }
.btn-primary.waiting { opacity: .7; }

.row { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
.pill { flex: none; font-size: 14px; font-weight: 600; padding: 3px 8px; border-radius: 4px;
        background: var(--primary-soft); color: var(--primary); }
.facts { display: grid; gap: 10px; margin-top: 12px; padding-top: 12px;
         border-top: 1px solid var(--line); }
.fact { display: flex; align-items: center; gap: 10px; color: var(--muted); }
.fact > span { display: grid; gap: 1px; min-width: 0; }
.fact b { color: var(--ink); }

.checking { margin: -4px 2px 0; }
.face-problem { border-color: var(--warn, var(--line)); display: grid; gap: 10px; }
.face-problem p { margin: 0; }
.anyway { min-height: 48px; padding: 10px 14px; border-radius: 6px; font-weight: 600;
          background: var(--surface); color: var(--primary); border: 1px solid var(--primary); }

.err { display: flex; align-items: flex-start; gap: 8px; margin: 0; font-size: 14px;
       background: var(--crit-soft); color: var(--crit); border-radius: 6px; padding: 10px 12px; }

.bottom { position: sticky; bottom: 0; padding: 12px 0 4px; margin-top: 16px;
          background: var(--bg); border-top: 1px solid var(--line); }
.btn-primary { display: flex; align-items: center; justify-content: center; gap: 6px;
               padding: 14px; min-height: 52px; border-radius: 6px; }
.btn-primary:disabled { opacity: 0.55; }
.odo input { min-width: 0; }
.foot { text-align: center; margin: 8px 0 0; }
</style>
