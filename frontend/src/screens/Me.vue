<script setup>
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { useRouter } from 'vue-router'
import { api, setCsrfToken } from '../api/client'
import { getMeta, setMeta, wipe } from '../db'
import * as outbox from '../sync/outbox'
import * as photoQueue from '../sync/photos'
import { pendingPings, flush as flushPings } from '../sync/pinger'
import Icon from '../components/Icon.vue'
import BottomSheet from '../components/BottomSheet.vue'
import ChangePasswordSheet from '../components/ChangePasswordSheet.vue'
import * as role from '../stores/role'
import * as permissions from '../lib/permissions'
import { t, language, setLanguage, LANGUAGES } from '../lib/i18n'

const router = useRouter()
const profile = ref(null)
const loading = ref(true)
const asked = ref({})

// `bootstrap` nests the rep's own facts under `field_user`, the site's under `settings`, and the
// three things a person may change here under `details`. This screen used to read all of them off
// the top level, where only `sales_mode` also happens to sit - so every login read "Field Rep"
// whatever its designation, and territory and the support line never showed at all.
const rep = computed(() => {
  const fu = profile.value?.field_user
  return fu && typeof fu === 'object' ? fu : {}
})
const details = computed(() => profile.value?.details || {})
const supportContact = computed(() => profile.value?.settings?.support_contact)
// Only a rep falls back to "Field Rep". A manager with no Field User row is not one.
const designation = computed(() =>
  rep.value.designation || (profile.value?.is_field_rep ? t('Field Rep') : ''))

const name = computed(() => details.value.full_name || profile.value?.full_name || rep.value.field_user || t('You'))
const initials = computed(() => {
  const words = String(name.value).trim().split(/\s+/).filter(Boolean)
  if (!words.length) return '?'
  const letters = words.length > 1 ? words[0][0] + words[words.length - 1][0] : words[0].slice(0, 2)
  return letters.toUpperCase()
})
const photoBroken = ref(false)
const photo = computed(() => (photoBroken.value ? '' : details.value.photo || ''))

const version = typeof __APP_VERSION__ === 'undefined' ? '' : __APP_VERSION__

// The screens that belong to the rep rather than to a shop or a day.
//
// A `computed`, not a plain const. A module-level array is built once when the file is first
// imported, so its labels would hold whichever language was current at that moment and never
// change again - the switch would appear to work on the rest of the screen and not on these
// four rows, which is worse than not translating them at all.
const LINKS = computed(() => [
  { to: '/performance', icon: 'target', title: t('My performance') },
  { to: '/cockpit', icon: 'list', title: t('How today is going') },
  { to: '/expense', icon: 'receipt', title: t('Claim expenses') },
  { to: '/deposit', icon: 'tag', title: t('Hand in cash') },
])

// What is wrong with this phone, in the one sentence a person can act on. Only what the app cannot
// work without; notifications are a convenience and never raise this.
const trouble = computed(() => permissions.problems(asked.value))
const attention = computed(() => {
  const bad = trouble.value
  if (bad.length === 2) return t('Location and camera are off. Tap to fix')
  if (bad[0] === 'location') return t('Location is off. Tap to fix')
  if (bad[0] === 'camera') return t('Camera is off. Tap to fix')
  return ''
})

async function load() {
  // The cached profile first, so this screen is never blank on a market connection.
  profile.value = await getMeta('profile')
  permissions.statuses().then((all) => { asked.value = all }).catch(() => {})
  try {
    const live = await api.bootstrap()
    await setMeta('profile', live)
    role.remember(live)
    profile.value = live
    photoBroken.value = false
  } catch {
    // Cached is fine. Nothing on this screen is worth an error message for.
  } finally {
    loading.value = false
  }
}

// ------------------------------------------------------------------------------ the password

const passwordOpen = ref(false)
const passwordDone = ref(false)

function passwordChanged() {
  passwordOpen.value = false
  passwordDone.value = true
}

// ------------------------------------------------------------------------------ signing out

// Signing out has to do three things, and used to do none of them: end the session on the
// server, empty this phone, and not strand work that never reached anybody.
//
// The third is the one that decides the shape. A rep taps this at the end of a day in a village
// with a morning of visits still queued. Wiping without asking loses that morning; refusing
// outright strands a rep who is handing the handset back. So: send what can be sent, then say
// plainly what is left and let them choose.
//
// It always asks, now, even with nothing waiting. One tap on a red button on a screen that is full
// of other buttons is how somebody who reads slowly clears their phone by accident.
const waiting = ref(0)
const signOutOpen = ref(false)
const checking = ref(false)
const signingOut = ref(false)

async function countWaiting() {
  return (await outbox.pendingCount()) + (await photoQueue.pendingCount()) + (await pendingPings())
}

async function askSignOut() {
  signOutOpen.value = true
  checking.value = true
  try {
    // One last push. Nothing is lost that could have been saved.
    if (navigator.onLine) {
      await outbox.drain().catch(() => {})
      await photoQueue.drain().catch(() => {})
      await flushPings().catch(() => {})
    }
    waiting.value = await countWaiting()
  } finally {
    checking.value = false
  }
}

function stay() {
  signOutOpen.value = false
}

async function finishSignOut() {
  signingOut.value = true
  try {
    // The session dies first. If the wipe fails half way, a phone with data on it is at least a
    // phone nobody can use to reach the server.
    await api.logout().catch(() => {})
    // The session's CSRF token goes with the session. Left behind it is harmless - the server
    // would refuse it - but a token for a session that no longer exists is one more thing on a
    // handed-back handset that looks like it belongs to the last rep.
    setCsrfToken(null)
    await wipe().catch(() => {})
    // A manager signing out and a rep signing in on the same handset must not inherit the tabs.
    role.forget()
    router.push('/login')
  } finally {
    signingOut.value = false
  }
}

// Coming back from the phone's settings (or from the Fix screen) re-reads the permissions, so the
// banner is gone the moment the problem is.
function recheck() {
  if (document.visibilityState === 'visible') {
    permissions.statuses().then((all) => { asked.value = all }).catch(() => {})
  }
}

onMounted(() => {
  load()
  document.addEventListener('visibilitychange', recheck)
})
onUnmounted(() => document.removeEventListener('visibilitychange', recheck))
</script>

<template>
  <div class="wrap">
    <!-- Language first. Somebody who cannot read this screen has to be able to fix that before
         anything else, and the two choices are each in their own script. -->
    <div class="langs" role="group" :aria-label="t('Language')">
      <button v-for="l in LANGUAGES" :key="l.code" type="button"
              class="opt" :class="{ on: language === l.code }"
              :aria-pressed="language === l.code"
              @click="setLanguage(l.code)">{{ l.label }}</button>
    </div>

    <header class="who card">
      <div class="avatar" aria-hidden="true">
        <img v-if="photo" :src="photo" alt="" @error="photoBroken = true" />
        <span v-else>{{ initials }}</span>
      </div>
      <div class="id">
        <h1>{{ name }}</h1>
        <p class="dim">
          {{ designation }}
          <template v-if="designation && rep.territory"> · </template>
          <template v-if="rep.territory">{{ rep.territory }}</template>
        </p>
        <p v-if="details.mobile_no" class="phone tnum">{{ details.mobile_no }}</p>
      </div>
    </header>

    <!-- Only when something is wrong. When all is well this does not exist: a green "all good"
         card is one more thing to read about nothing. -->
    <RouterLink v-if="attention" to="/me/phone" class="attention">
      <Icon name="alert" size="24" />
      <span>{{ attention }}</span>
      <Icon name="chevron" size="20" />
    </RouterLink>

    <p v-if="passwordDone" class="saved" role="status">{{ t('Password changed') }}</p>

    <nav class="card list" :aria-label="t('My work')">
      <RouterLink v-for="l in LINKS" :key="l.to" :to="l.to" class="row">
        <Icon :name="l.icon" size="24" />
        <b>{{ l.title }}</b>
        <Icon name="chevron" size="20" class="go" />
      </RouterLink>
    </nav>

    <nav class="card list" :aria-label="t('My account')">
      <RouterLink to="/me/details" class="row">
        <Icon name="person" size="24" />
        <b>{{ t('My details') }}</b>
        <Icon name="chevron" size="20" class="go" />
      </RouterLink>
      <button type="button" class="row" @click="passwordOpen = true">
        <Icon name="lock" size="24" />
        <b>{{ t('Change password') }}</b>
        <Icon name="chevron" size="20" class="go" />
      </button>
      <RouterLink to="/me/phone" class="row">
        <Icon name="phone" size="24" />
        <b>{{ t('Is my phone ready?') }}</b>
        <span v-if="trouble.length" class="fix">{{ t('Fix') }}</span>
        <Icon name="chevron" size="20" class="go" />
      </RouterLink>
    </nav>

    <div class="foot">
      <button type="button" class="out" @click="askSignOut">{{ t('Sign out') }}</button>
      <p class="dim fine">{{ t('Sends your work, then clears this phone.') }}</p>

      <a v-if="supportContact" class="help" :href="'tel:' + String(supportContact).replace(/[^\d+]/g, '')">
        {{ t('Need help? Call {contact}', { contact: supportContact }) }}
      </a>
      <p v-if="version" class="dim fine">{{ t('App version {v}', { v: version }) }}</p>
    </div>

    <ChangePasswordSheet v-if="passwordOpen" @close="passwordOpen = false"
                         @done="passwordChanged" />

    <!-- Always asks. With nothing waiting it is a plain "are you sure"; with something waiting the
         number is named, because "some data may be lost" is a sentence nobody can act on, and
         staying is the main button. -->
    <BottomSheet v-if="signOutOpen" :title="waiting && !checking ? '' : t('Sign out?')"
                 @close="stay">
      <p v-if="checking" class="dim">{{ t('Sending what is left…') }}</p>
      <template v-else-if="waiting">
        <p class="warn">
          <b class="tnum">
            {{ waiting === 1
                ? t('{n} thing has not reached the office.', { n: waiting })
                : t('{n} things have not reached the office.', { n: waiting }) }}
          </b>
        </p>
        <p>{{ t('If you sign out now, they are lost. Get signal and wait, then sign out.') }}</p>
      </template>
      <p v-else>{{ t('This clears FieldMate from this phone.') }}</p>

      <button type="button" class="btn-primary stay" :disabled="signingOut" @click="stay">
        {{ t('Stay') }}
      </button>
      <button v-if="!checking" type="button" class="leave" :disabled="signingOut"
              @click="finishSignOut">
        {{ signingOut ? t('Signing out…')
            : waiting ? t('Sign out and lose them') : t('Sign out') }}
      </button>
    </BottomSheet>
  </div>
</template>

<style scoped>
/* Sized so the whole screen fits on a phone without scrolling: 16-17px text, 52px rows. The first
   cut was 18px text and 64px rows, which on a 360px phone read as zoomed in and pushed the footer
   off the bottom. Every row is still above the 48px a thumb needs. */
.wrap { max-width: 560px; margin: 0 auto; padding: 12px; display: flex;
        flex-direction: column; gap: 8px; font-size: 16px; }
.card { background: var(--surface); border: 1px solid var(--line); border-radius: 8px; }
.dim { color: var(--muted); font-size: 16px; margin: 2px 0 0; }
.fine { font-size: 15px; text-align: center; margin: 0; }
.tnum { font-variant-numeric: tabular-nums; }

.langs { display: flex; gap: 8px; }
.opt { flex: 1; min-height: 48px; border: 1px solid var(--line); border-radius: 8px;
       background: var(--primary-soft); color: var(--primary); font-size: 18px; font-weight: 700; }
.opt.on { background: var(--primary); color: var(--on-primary); border-color: var(--primary); }

.who { display: flex; align-items: center; gap: 12px; padding: 12px; }
.avatar { width: 64px; height: 64px; border-radius: 10px; background: var(--primary);
          color: var(--on-primary); display: grid; place-items: center; flex: none;
          overflow: hidden; font-size: 24px; font-weight: 700; }
.avatar img { width: 100%; height: 100%; object-fit: cover; }
.id { min-width: 0; }
.id h1 { font-size: 20px; margin: 0; overflow-wrap: anywhere; }
.phone { margin: 2px 0 0; font-size: 16px; }

.attention { display: flex; align-items: center; gap: 10px; min-height: 52px; padding: 8px 12px;
             background: var(--warn-soft); color: var(--warn); border: 1px solid var(--warn);
             border-radius: 8px; text-decoration: none; font-weight: 700; font-size: 16px; }
.attention span { flex: 1; }
.saved { margin: 0; padding: 10px 12px; border-radius: 8px; background: var(--ok-soft);
         color: var(--ok); font-weight: 700; }

.list { display: flex; flex-direction: column; }
.row { display: flex; align-items: center; gap: 12px; min-height: 52px; padding: 6px 12px;
       background: transparent; border: 0; border-radius: 0; width: 100%; text-align: left;
       text-decoration: none; color: var(--ink); font-size: 17px; }
.row + .row { border-top: 1px solid var(--line); }
.row b { flex: 1; font-weight: 600; }
.go { color: var(--muted); }
.fix { background: var(--warn-soft); color: var(--warn); border-radius: 6px; padding: 2px 10px;
       font-weight: 700; font-size: 16px; }

.foot { margin-top: 4px; display: flex; flex-direction: column; gap: 4px; }
.out { min-height: 48px; border: 2px solid var(--crit); background: var(--surface);
       border-radius: 8px; color: var(--crit); font-size: 18px; font-weight: 700; }
.help { display: block; text-align: center; min-height: 48px; line-height: 48px; color: var(--primary);
        font-weight: 700; font-size: 16px; text-decoration: underline; }

.warn { margin: 0; padding: 12px; border-radius: 8px; background: var(--warn-soft);
        color: var(--warn); font-size: 18px; }
.stay { min-height: 52px; font-size: 18px; }
.leave { min-height: 52px; border: 2px solid var(--crit); background: var(--surface);
         color: var(--crit); border-radius: 8px; font-size: 16px; font-weight: 700; }
</style>
