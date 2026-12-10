<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { api } from '../api'
import { useShowStore } from '../store/show'
import { ui } from '../store/ui'
import { rangeColor } from '../store/rangeColors'
import { songPlayer } from '../audio/songPlayer'

const MIN_SONG_SECONDS = 10
const OPEN_FADE_SECONDS = 3 // 1s solid + 2s fade, see Timeline.vue

interface Row {
  key: number
  name: string
  start: number | ''
  end: number | ''
}

const emit = defineEmits<{ close: [] }>()
const store = useShowStore()
const song = store.selectedSong!
const songId = song.id
const total = song.durationSeconds ?? 0
const isReady = song.status === 'ready'
const maxSeconds = store.show?.settings.processMaxSeconds ?? 30 * 60
const busy = ref(false)
const error = ref('')

let nextKey = 0
const rows = ref<Row[]>([{ key: nextKey++, name: '', start: 0, end: '' }])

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

function addRow(): void {
  const prevEnd = num(rows.value[rows.value.length - 1]?.end ?? '')
  rows.value.push({ key: nextKey++, name: '', start: prevEnd ?? '', end: '' })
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
  if (end > total) return `End is past the end of the ${isReady ? 'song' : 'take'}`
  if (end - start < MIN_SONG_SECONDS) return `Must be at least ${MIN_SONG_SECONDS} seconds`
  if (!isReady && end - start > maxSeconds) return `Must be at most ${maxSeconds / 60} minutes`
  return ''
}
const errors = computed(() => rows.value.map(rowError))
const anyInvalid = computed(() => errors.value.some((e) => e))

// overlaps are allowed (e.g. a medley and its parts) but worth a heads-up
const overlapWarning = computed(() => {
  const valid = rows.value
    .map((r, i) => ({ i, start: num(r.start), end: num(r.end) }))
    .filter((r, i) => !errors.value[i] && r.start !== null && r.end !== null)
    .sort((a, b) => a.start! - b.start!)
  for (let k = 1; k < valid.length; k++) {
    if (valid[k].start! < valid[k - 1].end!) return `Songs ${valid[k - 1].i + 1} and ${valid[k].i + 1} overlap`
  }
  return ''
})

// colored spans on the timeline, only for rows with a usable start/end
watch(
  rows,
  (list) => {
    ui.copyIntoSongsPreview = list.flatMap((r, i) => {
      const start = num(r.start)
      const end = num(r.end)
      const color = rangeColor(i)
      if (start !== null && end !== null) return end > start ? [{ start, end, color }] : []
      // only one edge known: show a marker that fades out away from it
      if (start !== null) return [{ start, end: start + OPEN_FADE_SECONDS, color, open: 'start' as const }]
      if (end !== null) return [{ start: end - OPEN_FADE_SECONDS, end, color, open: 'end' as const }]
      return []
    })
  },
  { deep: true, immediate: true },
)
onUnmounted(() => {
  ui.copyIntoSongsPreview = null
})

async function submit(): Promise<void> {
  if (anyInvalid.value || busy.value || !rows.value.length) return
  busy.value = true
  error.value = ''
  try {
    await api.copyIntoSongs(
      songId,
      rows.value.map((r) => ({ name: r.name.trim(), startSeconds: r.start as number, endSeconds: r.end as number })),
    )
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
  <form class="copy-into-songs-panel" @submit.prevent="submit">
    <div class="title-row">
      <div class="title">
        <div class="eyebrow">Copy into songs</div>
        <h2>{{ song.name || '(untitled song)' }}</h2>
      </div>
      <button type="button" class="cancel-btn" @click="emit('close')">Cancel</button>
    </div>
    <div class="info">{{ isReady ? 'Song' : 'Take' }} length: {{ formatClock(total) }}. The {{ isReady ? 'song' : 'take' }} itself is not changed.</div>

    <div class="rows">
      <div v-for="(row, i) in rows" :key="row.key" class="song-row" :style="{ borderLeftColor: rangeColor(i) }">
        <div class="name-col">
          <input v-model="row.name" class="name-input" placeholder="Song name" />
          <div class="duration" :class="{ invalid: errors[i] }">
            {{ errors[i] || `Duration: ${formatClock((row.end as number) - (row.start as number))}` }}
          </div>
        </div>
        <section>
          <div class="heading-row">
            <div class="heading">Song start</div>
            <button type="button" class="pos-btn" @click="setToPosition(row, 'start')">Set to playback position</button>
          </div>
          <div class="field">
            <span>Seconds from start</span>
            <input v-model.number="row.start" type="number" min="0" step="any" placeholder="seconds" />
          </div>
        </section>
        <section>
          <div class="heading-row">
            <div class="heading">Song end</div>
            <button type="button" class="pos-btn" @click="setToPosition(row, 'end')">Set to playback position</button>
          </div>
          <div class="field">
            <span>Seconds from start</span>
            <input v-model.number="row.end" type="number" min="0" step="any" placeholder="seconds" />
          </div>
        </section>
        <button type="button" class="delete-btn" title="Remove this song" @click="removeRow(i)">✕</button>
      </div>
    </div>
    <button type="button" class="add-btn" @click="addRow">+ Add song</button>

    <div class="messages">
      <span v-if="error" class="invalid">{{ error }}</span>
      <span v-else-if="overlapWarning" class="warn">{{ overlapWarning }}</span>
    </div>
    <div class="footer">
      <span class="note">{{ isReady ? 'Each song is cut from the existing song, no reprocessing' : 'Each song is copied from the take and queued for processing' }}</span>
      <button type="submit" :disabled="anyInvalid || busy || !rows.length">
        Create {{ rows.length }} Song{{ rows.length === 1 ? '' : 's' }}
      </button>
    </div>
  </form>
</template>

<style scoped>
.copy-into-songs-panel {
  flex: 1;
  padding: 0.8rem 1rem;
  border: 2px solid #00e5ff;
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
.name-col {
  flex: 1 1 150px;
  display: flex;
  flex-direction: column;
  gap: 0.2rem;
}
.name-input {
  font-size: 1rem;
  background: #1c1c1c;
  color: inherit;
  border: 1px solid #333;
  padding: 0.25rem 0.5rem;
}
.duration {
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
