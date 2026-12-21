<script setup>
import Icon from './Icon.vue'
import { t } from '../lib/i18n'

// A sheet that rises from the bottom, never a box in the middle of the screen: the thumb is already
// down there, and a centred dialog is a reach on a phone held in one hand.
//
// It does not close itself on a tap outside. A rep halfway through typing a password who brushes
// the dark area should not lose three boxes of typing; the X and the buttons are the ways out.
defineProps({
  title: { type: String, default: '' },
})
const emit = defineEmits(['close'])
</script>

<template>
  <div class="veil" role="dialog" aria-modal="true" :aria-label="title">
    <div class="sheet">
      <span class="handle" aria-hidden="true"></span>
      <header v-if="title" class="top">
        <h2>{{ title }}</h2>
        <button type="button" class="x" :aria-label="t('Close')" @click="emit('close')">
          <Icon name="close" size="24" />
        </button>
      </header>
      <slot />
    </div>
  </div>
</template>

<style scoped>
.veil { position: fixed; inset: 0; z-index: 30; display: flex; align-items: flex-end;
        background: rgba(5, 23, 46, .6); }
.sheet { width: 100%; max-width: 560px; margin: 0 auto; background: var(--surface);
         border: 1px solid var(--line); border-bottom: 0; border-radius: 16px 16px 0 0;
         padding: 8px 16px calc(16px + env(safe-area-inset-bottom, 0px)); max-height: 92%;
         overflow-y: auto; display: flex; flex-direction: column; gap: 12px; }
.handle { align-self: center; width: 40px; height: 4px; border-radius: 4px; background: var(--line); }
.top { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.top h2 { margin: 0; font-size: 20px; }
.x { width: 48px; min-height: 48px; border: 0; background: transparent; color: var(--ink);
     display: grid; place-items: center; }
</style>
