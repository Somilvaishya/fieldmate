<script setup>
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { api } from '../api/client'
import { getMeta, setMeta } from '../db'
import { compress } from '../lib/image'
import Icon from '../components/Icon.vue'
import { t } from '../lib/i18n'

// Three things a person can change about themselves, and nothing else: the photo, the name, and
// the phone number. Name and photo take effect at once - neither is a key to anything. The number
// goes to the office first, because it is the one the office rings and, where mobile login is on,
// the one a rep signs in with.
//
// Online only, and it says so. A name or number queued on a phone and sent days later would land on
// whatever the record had become by then, and "saved" over a change that has not happened is worse
// than "try again when you have signal".

const loading = ref(true)
const start = ref({ name: '', mobile: '', photo: '', waiting: '', refused: null })
const name = ref('')
const mobile = ref('')
const photoData = ref('')
const photoPreview = ref('')
const photoBroken = ref(false)
const busy = ref(false)
const online = ref(navigator.onLine)
const nameError = ref('')
const mobileError = ref('')
const photoError = ref('')
const notice = ref(null)
const picker = ref(null)

function goOnline() { online.value = true }
function goOffline() { online.value = false }

// Ten digits however it was typed - the same forgiveness the server has, so the box never refuses
// what the server would have taken, and never accepts what it would refuse.
function tenDigits(value) {
  let digits = String(value || '').replace(/\D/g, '')
  if (digits.length === 12 && digits.startsWith('91')) digits = digits.slice(2)
  else if (digits.length === 11 && digits.startsWith('0')) digits = digits.slice(1)
  return /^\d{10}$/.test(digits) ? digits : null
}

const sameDigits = (a, b) => String(a || '').replace(/\D/g, '').slice(-10) === String(b || '').replace(/\D/g, '').slice(-10)

const nameChanged = computed(() => name.value.trim() !== start.value.name)
const mobileChanged = computed(
  () => !start.value.waiting && !sameDigits(mobile.value, start.value.mobile))
const dirty = computed(() => nameChanged.value || mobileChanged.value || !!photoData.value)

const shownPhoto = computed(() => photoPreview.value || (photoBroken.value ? '' : start.value.photo))
const initials = computed(() => {
  const words = (name.value || start.value.name || '').trim().split(/\s+/).filter(Boolean)
  if (!words.length) return '?'
  return (words.length > 1 ? words[0][0] + words[words.length - 1][0] : words[0].slice(0, 2)).toUpperCase()
})

function take(details) {
  start.value = {
    name: details.full_name || '',
    mobile: details.mobile_no || '',
    photo: details.photo || '',
    waiting: details.mobile_waiting || '',
    refused: details.mobile_status && details.mobile_status.status === 'Rejected'
      ? details.mobile_status : null,
  }
  name.value = start.value.name
  mobile.value = start.value.waiting || start.value.mobile
  photoData.value = ''
  photoPreview.value = ''
  photoBroken.value = false
}

async function load() {
  // The cached profile first, so the boxes are never empty on a market connection.
  const cached = await getMeta('profile')
  if (cached && cached.details) take(cached.details)
  try {
    take(await api.profileMine())
  } catch {
    // What the phone already has is fine to read; saving will say if there is no signal.
  } finally {
    loading.value = false
  }
}

async function remember(details) {
  const cached = (await getMeta('profile')) || {}
  await setMeta('profile', { ...cached, full_name: details.full_name, details })
}

async function choose(event) {
  // Held first: `event.target` is null again after the first await.
  const input = event.target
  const file = input.files && input.files[0]
  photoError.value = ''
  if (!file) return
  try {
    const shrunk = await compress(file, { maxKb: 100, maxPx: 512 })
    photoData.value = shrunk.dataUrl
    photoPreview.value = shrunk.dataUrl
  } catch {
    photoError.value = t('That photo could not be read. Take it again.')
  }
  input.value = ''
}

async function save() {
  nameError.value = mobileError.value = photoError.value = ''
  notice.value = null

  const cleanName = name.value.trim()
  if (nameChanged.value && cleanName.length < 2) {
    nameError.value = t('Enter your name.')
    return
  }
  let number = null
  if (mobileChanged.value) {
    number = tenDigits(mobile.value)
    if (!number) {
      mobileError.value = t('Enter a 10 digit number.')
      return
    }
  }
  if (!online.value) {
    notice.value = { tone: 'warn', text: t('No signal. Try again when you have signal.') }
    return
  }

  busy.value = true
  let sentNumber = false
  let saved = false
  try {
    if (nameChanged.value || photoData.value) {
      try {
        const details = await api.profileSave({
          full_name: nameChanged.value ? cleanName : undefined,
          photo: photoData.value || undefined,
        })
        await remember(details)
        // The number box is not the name's business: what was typed there stays typed, so a
        // refusal of the name does not wipe a number the rep has not sent yet.
        const typed = mobile.value
        take(details)
        mobile.value = typed
        saved = true
      } catch (e) {
        if (e && e.code === 'OFFLINE') throw e
        const said = e && e.message ? t(e.message) : t('That did not work. Try again.')
        if (photoData.value && !nameChanged.value) photoError.value = said
        else nameError.value = said
        return
      }
    }
    if (number) {
      try {
        const details = await api.profileRequestMobile(number)
        await remember(details)
        take(details)
        sentNumber = true
      } catch (e) {
        if (e && e.code === 'OFFLINE') throw e
        mobileError.value = e && e.message ? t(e.message) : t('That did not work. Try again.')
        return
      }
    }
    notice.value = {
      tone: 'ok',
      text: sentNumber ? t('Sent to the office. They will check it.') : saved ? t('Saved') : '',
    }
  } catch (e) {
    if (e && e.code === 'OFFLINE') {
      online.value = false
      notice.value = { tone: 'warn', text: t('No signal. Try again when you have signal.') }
    }
  } finally {
    busy.value = false
  }
}

onMounted(() => {
  window.addEventListener('online', goOnline)
  window.addEventListener('offline', goOffline)
  load()
})
onUnmounted(() => {
  window.removeEventListener('online', goOnline)
  window.removeEventListener('offline', goOffline)
})
</script>

<template>
  <div class="page">
    <header class="top">
      <RouterLink to="/me" class="back" :aria-label="t('Back')">
        <Icon name="back" size="24" />
      </RouterLink>
      <h1>{{ t('My details') }}</h1>
    </header>

    <div class="body">
      <section class="card photo">
        <div class="avatar">
          <img v-if="shownPhoto" :src="shownPhoto" alt="" @error="photoBroken = true" />
          <span v-else>{{ initials }}</span>
        </div>
        <button type="button" class="soft" @click="picker.click()">
          <Icon name="camera" size="24" /> {{ t('Change photo') }}
        </button>
        <input ref="picker" type="file" accept="image/*" hidden @change="choose" />
        <p v-if="photoError" class="err">{{ photoError }}</p>
        <p class="hint">{{ t('This is the photo your manager sees.') }}</p>
      </section>

      <section class="card">
        <label for="d-name">{{ t('Your name') }}</label>
        <input id="d-name" v-model="name" type="text" autocomplete="name"
               :aria-invalid="!!nameError" />
        <p v-if="nameError" class="err">{{ nameError }}</p>
      </section>

      <section class="card">
        <label for="d-mobile">{{ t('Phone number') }}</label>
        <input id="d-mobile" v-model="mobile" type="tel" inputmode="numeric"
               autocomplete="tel" :disabled="!!start.waiting" :aria-invalid="!!mobileError" />
        <p v-if="mobileError" class="err">{{ mobileError }}</p>

        <p v-if="start.waiting" class="waiting">
          {{ t('Waiting for the office: {number}', { number: start.waiting }) }}
        </p>
        <p v-else-if="start.refused" class="refused">
          {{ t('The office did not accept your new number.') }}
          <span v-if="start.refused.notes">{{ start.refused.notes }}</span>
        </p>
        <p v-else class="hint">
          {{ t('If you change this, the office will check it first. Until then, the old number works.') }}
        </p>
      </section>

      <p v-if="notice && notice.text" class="notice" :class="notice.tone" role="status">
        {{ notice.text }}
      </p>
    </div>

    <div class="tray">
      <button type="button" class="btn-primary save" :disabled="!dirty || busy || loading"
              @click="save">
        {{ busy ? t('Saving…') : t('Save') }}
      </button>
    </div>
  </div>
</template>

<style scoped>
.page { max-width: 560px; margin: 0 auto; min-height: 100%; display: flex; flex-direction: column;
        font-size: 16px; }
.top { display: flex; align-items: center; gap: 8px; padding: 8px 16px; background: var(--surface);
       border-bottom: 1px solid var(--line); }
.top h1 { font-size: 22px; margin: 0; }
.back { width: 48px; min-height: 48px; display: grid; place-items: center; color: var(--ink); }
.body { flex: 1; padding: 12px; display: flex; flex-direction: column; gap: 12px; }
.card { background: var(--surface); border: 1px solid var(--line); border-radius: 8px; padding: 12px;
        display: flex; flex-direction: column; gap: 6px; }
.photo { align-items: center; text-align: center; }
.avatar { width: 96px; height: 96px; border-radius: 999px; background: var(--primary);
          color: var(--on-primary); display: grid; place-items: center; overflow: hidden;
          font-size: 32px; font-weight: 700; }
.avatar img { width: 100%; height: 100%; object-fit: cover; }
label { font-size: 17px; font-weight: 700; }
input[type='text'], input[type='tel'] { min-height: 48px; font-size: 17px; }
input:disabled { background: var(--primary-soft); color: var(--muted); }
.soft { width: 100%; min-height: 48px; border: 1px solid var(--line); background: var(--primary-soft);
        color: var(--primary); font-size: 17px; font-weight: 700; display: flex; align-items: center;
        justify-content: center; gap: 8px; }
.hint { margin: 0; color: var(--muted); font-size: 16px; }
.err { margin: 0; color: var(--crit); font-size: 16px; }
.waiting, .refused { margin: 0; padding: 12px; border-radius: 8px; background: var(--warn-soft);
                     color: var(--warn); font-weight: 700; }
.refused { background: var(--crit-soft); color: var(--crit); }
.refused span { display: block; font-weight: 400; }
.notice { margin: 0; padding: 12px 16px; border-radius: 8px; font-weight: 700; }
.notice.ok { background: var(--ok-soft); color: var(--ok); }
.notice.warn { background: var(--warn-soft); color: var(--warn); }
.tray { position: sticky; bottom: 0; background: var(--surface); border-top: 1px solid var(--line);
        padding: 8px 12px calc(8px + env(safe-area-inset-bottom, 0px)); }
.save { min-height: 52px; font-size: 18px; }
.save:disabled { background: var(--primary-soft); color: var(--muted); cursor: default; }
</style>
