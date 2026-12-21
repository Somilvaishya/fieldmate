<script setup>
import { ref, computed, onMounted, onUnmounted } from 'vue'
import Icon from '../components/Icon.vue'
import * as permissions from '../lib/permissions'
import { t } from '../lib/i18n'

// Three things the app needs from the phone, each with one honest button.
//
// Not switches. This is a website installed on the phone, and a website can ask for a permission
// once but cannot turn one back on after somebody has said no - not with a script, and not by
// opening the phone's App info page, which lists none of these anyway (Chrome keeps them as site
// permissions). So a permission that is off shows three steps to do by hand, and "I did it" reads
// it again.
//
// Location is only worked out while the app is open on the screen. Nothing here promises more.

const all = ref({ location: 'not_asked', camera: 'not_asked', notifications: 'not_asked' })
const working = ref('')
const stillOff = ref('')
const loading = ref(true)

const site = location.host

const ROWS = computed(() => [
  { kind: 'location', icon: 'pin', title: t('Location'), why: t('To start your day and visit a shop'),
    ask: t('Turn on Location'), setting: t('Location') },
  { kind: 'camera', icon: 'camera', title: t('Camera'), why: t('For your photo and shop photos'),
    ask: t('Turn on Camera'), setting: t('Camera') },
  { kind: 'notifications', icon: 'chat', title: t('Notifications'),
    why: t('For reminders from the office'), ask: t('Turn on Notifications'),
    setting: t('Notifications') },
].filter((r) => all.value[r.kind] !== 'unsupported'))

const ready = computed(() => ROWS.value.every((r) => all.value[r.kind] === 'on'))

// A function, not a constant object: a label read once at import would stay in whichever language
// was current then.
function wordFor(state) {
  if (state === 'on') return t('On')
  if (state === 'off') return t('Off')
  return t('Not asked yet')
}

async function refresh() {
  all.value = await permissions.statuses()
  loading.value = false
}

async function turnOn(kind) {
  working.value = kind
  stillOff.value = ''
  try {
    all.value = { ...all.value, [kind]: await permissions.ask(kind) }
  } finally {
    working.value = ''
  }
}

async function checkAgain(kind) {
  stillOff.value = ''
  all.value = { ...all.value, [kind]: await permissions.status(kind) }
  if (all.value[kind] !== 'on') stillOff.value = kind
}

// Back from the phone's settings: read them again without being asked. The tap on "I did it" is the
// fallback for a phone that does not tell the page it was away.
function back() {
  if (document.visibilityState === 'visible') refresh()
}

onMounted(() => {
  refresh()
  document.addEventListener('visibilitychange', back)
})
onUnmounted(() => document.removeEventListener('visibilitychange', back))
</script>

<template>
  <div class="page">
    <header class="top">
      <RouterLink to="/me" class="back" :aria-label="t('Back')">
        <Icon name="back" size="24" />
      </RouterLink>
      <h1>{{ t('Is my phone ready?') }}</h1>
    </header>

    <div class="body">
      <p v-if="!loading && ready" class="ready" role="status">
        <Icon name="check" size="32" /> {{ t('Your phone is ready') }}
      </p>
      <p v-else class="lead">{{ t('FieldMate needs these three things to work well.') }}</p>

      <article v-for="r in ROWS" :key="r.kind" class="card" :data-kind="r.kind">
        <div class="head">
          <Icon :name="r.icon" size="28" />
          <b>{{ r.title }}</b>
          <span class="word" :class="all[r.kind]">{{ wordFor(all[r.kind]) }}</span>
        </div>
        <p class="why">{{ r.why }}</p>

        <button v-if="all[r.kind] === 'not_asked'" type="button" class="btn-primary act"
                :disabled="working === r.kind" @click="turnOn(r.kind)">
          {{ r.ask }}
        </button>

        <!-- Said no. The page cannot undo that, so the steps are on the card, not behind a tap. -->
        <template v-else-if="all[r.kind] === 'off'">
          <ol class="steps">
            <li><i>1</i><span>{{ t('Open the Chrome app and tap the three dots at the top right.') }}</span></li>
            <li><i>2</i><span>{{ t('Tap Settings, then Site settings, then {setting}.', { setting: r.setting }) }}</span></li>
            <li><i>3</i><span>{{ t('Find {site}, tap it and choose Allow. Then come back here.', { site }) }}</span></li>
          </ol>
          <p v-if="stillOff === r.kind" class="still">
            {{ t('Still off. Check the steps again.') }}
          </p>
          <button type="button" class="btn-primary act" @click="checkAgain(r.kind)">
            {{ t('I did it') }}
          </button>
        </template>
      </article>

      <p class="fine">{{ t('Your location is only noted while FieldMate is open on the screen.') }}</p>
    </div>
  </div>
</template>

<style scoped>
.page { max-width: 560px; margin: 0 auto; font-size: 16px; }
.top { display: flex; align-items: center; gap: 8px; padding: 8px 16px; background: var(--surface);
       border-bottom: 1px solid var(--line); }
.top h1 { font-size: 22px; margin: 0; }
.back { width: 48px; min-height: 48px; display: grid; place-items: center; color: var(--ink); }
.body { padding: 12px; display: flex; flex-direction: column; gap: 10px; }
.lead { margin: 0; font-size: 17px; }
.ready { margin: 0; display: flex; align-items: center; gap: 12px; padding: 12px; border-radius: 8px;
         background: var(--ok-soft); color: var(--ok); font-size: 18px; font-weight: 700; }
.card { background: var(--surface); border: 1px solid var(--line); border-radius: 8px; padding: 12px;
        display: flex; flex-direction: column; gap: 8px; }
.head { display: flex; align-items: center; gap: 12px; }
.head b { flex: 1; font-size: 18px; }
.word { border-radius: 6px; padding: 4px 10px; font-weight: 700; font-size: 16px; }
.word.on { background: var(--ok-soft); color: var(--ok); }
.word.off { background: var(--crit-soft); color: var(--crit); }
.word.not_asked { background: var(--warn-soft); color: var(--warn); }
.why { margin: 0; color: var(--muted); }
.act { min-height: 52px; font-size: 18px; }
.steps { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 8px; }
.steps li { display: flex; gap: 10px; align-items: flex-start; }
.steps i { flex: none; width: 28px; height: 28px; border-radius: 999px; background: var(--primary);
           color: var(--on-primary); display: grid; place-items: center; font-style: normal;
           font-weight: 700; }
.still { margin: 0; padding: 10px 12px; border-radius: 8px; background: var(--warn-soft);
         color: var(--warn); font-weight: 700; }
.fine { margin: 0; color: var(--muted); font-size: 16px; text-align: center; }
</style>
