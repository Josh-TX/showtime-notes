<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { api } from '../api'
import { useShowStore } from '../store/show'
import { ui } from '../store/ui'
import { songPlayer } from '../audio/songPlayer'

const MIN_TRIMMED_SECONDS = 10

const emit = defineEmits<{ close: [] }>()
const store = useShowStore()
const song = store.selectedSong!
const songId = song.id
const songName = song.name
const total = song.durationSeconds ?? 0
const noteTimes = song.timelineNotes.map((n) => n.timeSeconds)
const busy = ref(false)
const error = ref('')

// number inputs: v-model.number yields '' when the field is empty/invalid
const startInput = ref<number | ''>(0)
const endInput = ref<number | ''>(Math.round(total * 1000) / 1000)

function toSeconds(v: number | ''): number | null {
  return typeof v === 'number' && Number.isFinite(v) && v >= 0 ? v : null
}
function formatClock(seconds: number): string {
  const ms = Math.round(Math.max(0, seconds) * 1000)
  const m = Math.floor(ms / 60000)
  const s = (ms % 60000) / 1000
  return `${m}:${s < 10 ? '0' : ''}${s}`
}
// kept range, in seconds from the start of the song
const start = computed(() => toSeconds(startInput.value))
const end = computed(() => toSeconds(endInput.value))

// orange bars on the timeline (seconds removed from each side); only non-zero trims are drawn
watch(
  [start, end],
  ([s, e]) => {
    ui.trimPreview = { start: s ?? 0, end: e === null ? 0 : Math.max(0, total - e) }
  },
  { immediate: true },
)
onUnmounted(() => {
  ui.trimPreview = null
})

function round3(v: number): number {
  return Math.round(v * 1000) / 1000
}
function setStartToPosition(): void {
  startInput.value = round3(Math.min(total, Math.max(0, songPlayer.position)))
}
function setEndToPosition(): void {
  endInput.value = round3(Math.min(total, Math.max(0, songPlayer.position)))
}

const NOTHING_TO_TRIM = 'Nothing would be trimmed'

const validation = computed<string>(() => {
  if (start.value === null) return 'Invalid start'
  if (end.value === null) return 'Invalid end'
  if (end.value > total) return 'End is past the end of the song'
  if (start.value === 0 && end.value >= total) return NOTHING_TO_TRIM
  if (end.value - start.value < MIN_TRIMMED_SECONDS) {
    return `Result must be at least ${MIN_TRIMMED_SECONDS} seconds`
  }
  return ''
})

const lostNotes = computed(() =>
  validation.value ? 0 : noteTimes.filter((t) => t < start.value! || t > end.value!).length,
)

async function submit(): Promise<void> {
  if (validation.value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    await api.trimSong(songId, { startSeconds: start.value!, endSeconds: end.value! })
    emit('close')
  } catch (err) {
    console.error(err)
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <form class="trim-panel" @submit.prevent="submit">
    <div class="title-row">
      <div class="title">
        <div class="eyebrow">Trim Song</div>
        <h2>{{ songName }}</h2>
      </div>
      <button type="button" class="cancel-btn" @click="emit('close')">Cancel trim</button>
    </div>
    <div class="original-duration">Original duration: {{ formatClock(total) }}</div>
    <div class="original-duration output-duration">
      Output duration: {{ validation ? '—' : formatClock(end! - start!) }}
    </div>

    <div class="columns">
    <section>
      <div class="heading">New start</div>
      <div class="row">
        <span>Seconds from start</span>
        <input v-model.number="startInput" type="number" min="0" step="any" placeholder="seconds" />
      </div>
      <button type="button" class="pos-btn" @click="setStartToPosition">Set to playback position</button>
    </section>

    <section>
      <div class="heading">New end</div>
      <div class="row">
        <span>Seconds from start</span>
        <input v-model.number="endInput" type="number" min="0" step="any" placeholder="seconds" />
      </div>
      <button type="button" class="pos-btn" @click="setEndToPosition">Set to playback position</button>
    </section>
    </div>

    <div class="messages">
      <span v-if="error || (validation && validation !== NOTHING_TO_TRIM)" class="invalid">{{ error || validation }}</span>
      <span v-else-if="lostNotes" class="warn">{{ lostNotes }} timeline note{{ lostNotes === 1 ? '' : 's' }} will be deleted</span>
    </div>

    <div class="footer">
      <span v-if="validation === NOTHING_TO_TRIM" class="warn-note">{{ NOTHING_TO_TRIM }}</span>
      <span v-else class="undo-note">This cannot be undone</span>
      <button type="submit" :disabled="!!validation || busy">Trim</button>
    </div>
  </form>
</template>

<style scoped>
.trim-panel {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 0.8rem;
  padding: 0.8rem 1rem;
  border: 2px solid #ff6a00;
  border-radius: 8px;
  overflow-y: auto;
}
.trim-panel > :not(.title-row) {
  max-width: 760px;
}
.columns {
  display: flex;
  flex-wrap: wrap;
  gap: 0.8rem 2rem;
}
.columns > section {
  flex: 1 1 260px;
}
.title-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 0.5rem;
}
.title {
  min-width: 0;
}
.title h2 {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.cancel-btn {
  flex-shrink: 0;
  font-size: 0.8rem;
  padding: 0.2rem 0.6rem;
}
h2 {
  margin: 0;
  font-size: 1.1rem;
}
section {
  display: flex;
  flex-direction: column;
  gap: 0.1rem;
}
.pos-btn {
  align-self: flex-end;
  margin-top: 0.3rem;
  font-size: 0.8rem;
  padding: 0.2rem 0.6rem;
}
.heading {
  font-weight: 600;
}
.row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 0.6rem;
  font-size: 0.9rem;
  color: #aaa;
}
.row input {
  width: 8rem;
  font-size: 1rem;
  background: #1c1c1c;
  color: inherit;
  border: 1px solid #333;
  padding: 0.25rem 0.5rem;
}
.output-duration {
  margin-top: -0.7rem;
}
.eyebrow {
  margin-bottom: 0.1rem;
  font-size: 0.8rem;
  text-transform: uppercase;
  letter-spacing: 0.08em;
  color: #888;
}
.original-duration {
  margin-top: -0.5rem;
  font-size: 0.9rem;
  color: #aaa;
}
.messages {
  min-height: 1.4rem;
  font-size: 0.9rem;
}
.invalid,
.warn {
  color: #e0a13e;
}
.invalid {
  color: #e05a5a;
}
.warn-note {
  font-size: 0.8rem;
  color: #e0a13e;
}
.undo-note {
  font-size: 0.8rem;
  color: #e05a5a;
}
.footer {
  display: flex;
  justify-content: flex-end;
  align-items: center;
  gap: 0.8rem;
}
</style>
