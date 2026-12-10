<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { api } from '../api'
import { useShowStore } from '../store/show'
import { ui } from '../store/ui'
import { rangeColor } from '../store/rangeColors'
import { songPlayer } from '../audio/songPlayer'

const OPEN_FADE_SECONDS = 3 // 1s solid + 2s fade, see Timeline.vue

interface Row {
  key: number
  start: number | ''
  end: number | ''
}

const emit = defineEmits<{ close: [] }>()
const store = useShowStore()
const song = store.selectedSong!
const songId = song.id
const total = song.durationSeconds ?? 0
const error = ref('')

let nextKey = 0
// draft copy of the saved ranges; nothing is saved until Save
const rows = ref<Row[]>(song.hiddenVocalRanges.map((r) => ({ key: nextKey++, start: r.startSeconds, end: r.endSeconds })))

function num(v: number | ''): number | null {
  return typeof v === 'number' && Number.isFinite(v) && v >= 0 ? v : null
}
function formatClock(seconds: number): string {
  const ms = Math.round(Math.max(0, seconds) * 1000)
  const h = Math.floor(ms / 3600000)
  const m = Math.floor((ms % 3600000) / 60000)
  const s = (ms % 60000) / 1000
  return `${h ? `${h}:${m < 10 ? '0' : ''}${m}` : m}:${s < 10 ? '0' : ''}${s}`
}
function round3(v: number): number {
  return Math.round(v * 1000) / 1000
}

// edges dragged on the timeline
watch(
  () => ui.hideVocalsEdit,
  (edit) => {
    const row = edit && rows.value[edit.index]
    if (edit && row) row[edit.field] = round3(edit.value)
  },
)

// ranges drawn by right-dragging on the timeline
watch(
  () => ui.hideVocalsAdded.length,
  () => {
    for (const r of ui.hideVocalsAdded.splice(0)) {
      rows.value.push({ key: nextKey++, start: round3(r.start), end: round3(r.end) })
    }
  },
)
watch(() => rows.value.length, (n) => (ui.hideVocalsRowCount = n), { immediate: true })

function addRow(): void {
  const prevEnd = num(rows.value[rows.value.length - 1]?.end ?? '')
  rows.value.push({ key: nextKey++, start: prevEnd ?? '', end: '' })
}
function removeRow(index: number): void {
  rows.value.splice(index, 1)
}
function setToPosition(row: Row, field: 'start' | 'end'): void {
  row[field] = round3(Math.min(total, Math.max(0, songPlayer.position)))
}

function rowError(row: Row): string {
  const start = num(row.start)
  const end = num(row.end)
  if (start === null) return 'Invalid start'
  if (end === null) return 'Invalid end'
  if (start >= total) return 'Start is past the end of the song'
  if (end <= start) return 'End must be after start'
  return ''
}
const errors = computed(() => rows.value.map(rowError))

// colored spans over the vocal lane of the timeline, only for rows with a usable start/end
watch(
  rows,
  (list) => {
    ui.hideVocalsPreview = list.flatMap((r, i) => {
      const start = num(r.start)
      const end = num(r.end)
      const color = rangeColor(i)
      if (start !== null && end !== null) return end > start ? [{ index: i, start, end: Math.min(end, total), color }] : []
      // only one edge known: show a marker that fades out away from it
      if (start !== null) return [{ index: i, start, end: start + OPEN_FADE_SECONDS, color, open: 'start' as const }]
      if (end !== null) return [{ index: i, start: end - OPEN_FADE_SECONDS, end, color, open: 'end' as const }]
      return []
    })
  },
  { deep: true, immediate: true },
)
onUnmounted(() => {
  ui.hideVocalsPreview = null
  ui.hideVocalsDrag = null
  ui.hideVocalsEdit = null
  ui.hideVocalsAdded = []
})

// auto-save: every edit (debounced) saves the valid rows; incomplete/invalid rows just stay in the draft
const SAVE_DELAY_MS = 300
let saveTimer: ReturnType<typeof setTimeout> | undefined
let saving: Promise<void> | null = null
let dirty = false

function scheduleSave(): void {
  dirty = true
  clearTimeout(saveTimer)
  saveTimer = setTimeout(flush, SAVE_DELAY_MS)
}
async function flush(): Promise<void> {
  clearTimeout(saveTimer)
  if (saving) return saving.then(flush)
  if (!dirty) return
  dirty = false
  const ranges = rows.value
    .filter((_, i) => !errors.value[i])
    .map((r) => ({ startSeconds: r.start as number, endSeconds: Math.min(r.end as number, total) }))
  saving = api
    .setHiddenVocalRanges(songId, ranges)
    .then(() => {
      error.value = ''
    })
    .catch((err) => {
      console.error(err)
      error.value = err instanceof Error ? err.message : String(err)
    })
    .finally(() => {
      saving = null
    })
  await saving
}
watch(rows, scheduleSave, { deep: true })

async function back(): Promise<void> {
  await flush()
  emit('close')
}
</script>

<template>
  <div class="hide-vocals-panel">
    <div class="title-row">
      <div class="title">
        <div class="eyebrow">Hide vocal waves</div>
        <h2>{{ song.name || '(untitled song)' }}</h2>
      </div>
      <button type="button" class="cancel-btn" @click="back">Back</button>
    </div>
    <div class="info">Right click and drag to quickly create hide ranges</div>

    <div class="rows">
      <div v-for="(row, i) in rows" :key="row.key" class="song-row" :style="{ borderLeftColor: rangeColor(i) }">
        <section>
          <div class="heading-row">
            <div class="heading">Start</div>
            <button type="button" class="pos-btn" @click="setToPosition(row, 'start')">Set to playback position</button>
          </div>
          <div class="field">
            <span>Seconds from start</span>
            <input v-model.number="row.start" type="number" min="0" step="any" placeholder="seconds" />
          </div>
        </section>
        <section>
          <div class="heading-row">
            <div class="heading">End</div>
            <button type="button" class="pos-btn" @click="setToPosition(row, 'end')">Set to playback position</button>
          </div>
          <div class="field">
            <span>Seconds from start</span>
            <input v-model.number="row.end" type="number" min="0" step="any" placeholder="seconds" />
          </div>
        </section>
        <div class="duration" :class="{ invalid: errors[i] }">
          {{ errors[i] || `Duration: ${formatClock(Math.min(row.end as number, total) - (row.start as number))}` }}
        </div>
        <button type="button" class="delete-btn" title="Remove this range" @click="removeRow(i)">✕</button>
      </div>
    </div>
    <button type="button" class="add-btn" @click="addRow">+ Add range</button>

    <div class="messages">
      <span v-if="error" class="invalid">{{ error }}</span>
    </div>
  </div>
</template>

<style scoped>
.hide-vocals-panel {
  flex: 1;
  padding: 0.8rem 1rem;
  border: 2px solid #7b9bc9;
  border-radius: 8px;
  display: flex;
  flex-direction: column;
  gap: 0.6rem;
  overflow-y: auto;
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
  margin: 0;
  font-size: 1.1rem;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.eyebrow {
  margin-bottom: 0.1rem;
  font-size: 0.8rem;
  text-transform: uppercase;
  letter-spacing: 0.08em;
  color: #888;
}
.cancel-btn,
.add-btn,
.pos-btn {
  flex-shrink: 0;
  font-size: 0.8rem;
  padding: 0.2rem 0.6rem;
}
.add-btn {
  align-self: flex-start;
}
.info {
  font-size: 0.9rem;
  color: #aaa;
}
.rows {
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
}
.song-row {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  gap: 0.6rem 1.5rem;
  padding: 0.4rem 0.6rem;
  border-left: 4px solid;
  background: #16161a;
}
.duration {
  margin-right: auto;
  font-size: 0.85rem;
  color: #aaa;
}
.duration.invalid {
  color: #e05a5a;
}
section {
  flex: 0 1 310px;
  display: flex;
  flex-direction: column;
  gap: 0.3rem;
}
.heading-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 0.6rem;
}
.heading {
  font-weight: 600;
}
.field {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 0.6rem;
  font-size: 0.9rem;
  color: #aaa;
}
.field input {
  width: 7rem;
  font-size: 1rem;
  background: #1c1c1c;
  color: inherit;
  border: 1px solid #333;
  padding: 0.25rem 0.5rem;
}
.delete-btn {
  margin-left: auto;
  font-size: 0.8rem;
  padding: 0.2rem 0.5rem;
  color: #e05050;
  border-color: #5a2a2a;
}
.messages {
  min-height: 1.2rem;
  font-size: 0.9rem;
}
.invalid {
  color: #e05a5a;
}
.warn {
  color: #e0a13e;
}
.footer {
  display: flex;
  justify-content: flex-end;
  align-items: center;
  gap: 0.8rem;
}
.note {
  font-size: 0.8rem;
  color: #888;
}
</style>
