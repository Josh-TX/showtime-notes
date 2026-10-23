<script setup lang="ts" generic="T extends string">
import { onBeforeUnmount, ref } from 'vue'

defineProps<{
  options: readonly T[]
  fontSize?: string
  accent?: string
}>()
const model = defineModel<T>({ required: true })

const query = window.matchMedia('(max-width: 1024px)')
const compact = ref(query.matches)
const onQuery = (e: MediaQueryListEvent) => {
  compact.value = e.matches
  open.value = false
}
query.addEventListener('change', onQuery)

const open = ref(false)
const root = ref<HTMLElement | null>(null)
const onDocDown = (e: Event) => {
  if (root.value && !root.value.contains(e.target as Node)) open.value = false
}
const onKey = (e: KeyboardEvent) => {
  if (e.key === 'Escape') open.value = false
}
document.addEventListener('pointerdown', onDocDown)
document.addEventListener('keydown', onKey)
onBeforeUnmount(() => {
  query.removeEventListener('change', onQuery)
  document.removeEventListener('pointerdown', onDocDown)
  document.removeEventListener('keydown', onKey)
})

function pick(option: T) {
  model.value = option
  open.value = false
}
</script>

<template>
  <div
    v-if="compact"
    ref="root"
    class="radio-dropdown"
    :style="{ fontSize: fontSize ?? '1rem', '--accent': accent ?? '#3b82f6' }"
  >
    <button type="button" class="trigger" aria-haspopup="listbox" :aria-expanded="open" @click="open = !open">
      {{ model }} <span class="caret">▾</span>
    </button>
    <div v-if="open" class="menu" role="radiogroup">
      <button
        v-for="option in options"
        :key="option"
        type="button"
        role="radio"
        :aria-checked="model === option"
        :class="{ selected: model === option }"
        @click="pick(option)"
      >
        {{ option }}
      </button>
    </div>
  </div>
  <div v-else class="radio-button-group" role="radiogroup" :style="{ fontSize: fontSize ?? '1rem', '--accent': accent ?? '#3b82f6' }">
    <button
      v-for="option in options"
      :key="option"
      type="button"
      role="radio"
      :aria-checked="model === option"
      :class="{ selected: model === option }"
      @click="model = option"
    >
      {{ option }}
    </button>
  </div>
</template>

<style scoped>
/* all sizes in em so the whole group scales with the fontSize input */
.radio-button-group {
  display: inline-flex;
}
button {
  font-size: 1em;
  padding: 0.2em 0.7em;
  line-height: 1.2;
  border: 0;
  border-bottom: 2px solid transparent;
  border-radius: 0;
  background: #1c1d21;
  color: inherit;
  cursor: pointer;
}
.radio-dropdown {
  position: relative;
  display: inline-block;
}
.trigger {
  white-space: nowrap;
}
.caret {
  font-size: 0.8em;
  opacity: 0.7;
}
.menu {
  position: absolute;
  top: 100%;
  left: 0;
  z-index: 50;
  display: flex;
  flex-direction: column;
  min-width: 100%;
  border: 1px solid #2a2a2a;
}
.menu button {
  text-align: left;
  white-space: nowrap;
}
.menu button.selected {
  border-bottom-color: transparent;
  background: #26272c;
  box-shadow: inset 2px 0 var(--accent);
}
.radio-button-group button + button {
  border-left: 1px solid #2a2a2a;
}
button:hover {
  background: #26272c;
}
button.selected {
  border-bottom-color: var(--accent);
}
</style>
