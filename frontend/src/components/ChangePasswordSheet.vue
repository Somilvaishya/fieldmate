<script setup>
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { api } from '../api/client'
import BottomSheet from './BottomSheet.vue'
import { t } from '../lib/i18n'

// Three boxes and one button. The rules are the server's, not ours: it applies Frappe's own
// password policy, so this sheet states the one floor it is sure of and shows whatever the server
// says when a password is refused for anything else.
const emit = defineEmits(['close', 'done'])

const oldPassword = ref('')
const newPassword = ref('')
const again = ref('')
const showOld = ref(false)
const showNew = ref(false)
const showAgain = ref(false)
const busy = ref(false)
const online = ref(navigator.onLine)
const oldError = ref('')
const newError = ref('')
const againError = ref('')

const filled = computed(() => !!(oldPassword.value && newPassword.value && again.value))
const canSave = computed(() => filled.value && online.value && !busy.value)

function goOnline() { online.value = true }
function goOffline() { online.value = false }
onMounted(() => {
  window.addEventListener('online', goOnline)
  window.addEventListener('offline', goOffline)
})
onUnmounted(() => {
  window.removeEventListener('online', goOnline)
  window.removeEventListener('offline', goOffline)
})

// Which box a refusal belongs under. The server answers in a sentence; these two are about the
// old password and everything else is about the new one.
const ABOUT_THE_OLD = ['Old password is not right.', 'Too many wrong tries. Wait a few minutes and try again.']

async function save() {
  oldError.value = newError.value = againError.value = ''
  if (newPassword.value !== again.value) {
    againError.value = t('The two new passwords are different.')
    return
  }
  busy.value = true
  try {
    await api.profileChangePassword(oldPassword.value, newPassword.value)
    emit('done')
  } catch (e) {
    const said = e && e.message ? e.message : ''
    if (e && e.code === 'OFFLINE') {
      online.value = false
    } else if (ABOUT_THE_OLD.includes(said)) {
      oldError.value = t(said)
    } else {
      newError.value = said ? t(said) : t('That did not work. Try again.')
    }
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <BottomSheet :title="t('Change password')" @close="emit('close')">
    <div class="field">
      <label for="pw-old">{{ t('Old password') }}</label>
      <div class="box">
        <input id="pw-old" v-model="oldPassword" :type="showOld ? 'text' : 'password'"
               autocomplete="current-password" :aria-invalid="!!oldError" />
        <button type="button" class="show" @click="showOld = !showOld">
          {{ showOld ? t('Hide') : t('Show') }}
        </button>
      </div>
      <p v-if="oldError" class="err">{{ oldError }}</p>
    </div>

    <div class="field">
      <label for="pw-new">{{ t('New password') }}</label>
      <div class="box">
        <input id="pw-new" v-model="newPassword" :type="showNew ? 'text' : 'password'"
               autocomplete="new-password" :aria-invalid="!!newError" />
        <button type="button" class="show" @click="showNew = !showNew">
          {{ showNew ? t('Hide') : t('Show') }}
        </button>
      </div>
      <p v-if="newError" class="err">{{ newError }}</p>
    </div>

    <div class="field">
      <label for="pw-again">{{ t('New password again') }}</label>
      <div class="box">
        <input id="pw-again" v-model="again" :type="showAgain ? 'text' : 'password'"
               autocomplete="new-password" :aria-invalid="!!againError" />
        <button type="button" class="show" @click="showAgain = !showAgain">
          {{ showAgain ? t('Hide') : t('Show') }}
        </button>
      </div>
      <p v-if="againError" class="err">{{ againError }}</p>
    </div>

    <p class="hint">{{ t('Use at least 8 letters or numbers.') }}</p>
    <p v-if="!online" class="offline">{{ t('You need signal to change your password.') }}</p>

    <button type="button" class="btn-primary save" :disabled="!canSave" @click="save">
      {{ busy ? t('Saving…') : t('Save password') }}
    </button>
  </BottomSheet>
</template>

<style scoped>
.field { display: flex; flex-direction: column; gap: 6px; }
label { font-size: 17px; font-weight: 600; }
.box { position: relative; }
.box input { min-height: 48px; font-size: 17px; padding-right: 84px; }
.show { position: absolute; right: 0; top: 0; min-height: 48px; min-width: 72px; border: 0;
        background: transparent; color: var(--primary); font-size: 16px; font-weight: 700; }
.err { margin: 0; color: var(--crit); font-size: 16px; }
.hint { margin: 0; color: var(--muted); font-size: 16px; }
.offline { margin: 0; color: var(--warn); background: var(--warn-soft); border-radius: 8px;
           padding: 10px 12px; font-size: 16px; }
.save { min-height: 52px; font-size: 18px; }
.save:disabled { background: var(--primary-soft); color: var(--muted); cursor: default; }
</style>
