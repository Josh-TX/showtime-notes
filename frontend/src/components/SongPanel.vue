<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { api } from '../api'
import { useShowStore } from '../store/show'
import { duplicateModal as duplicateModalRef } from '../store/songActions'
import { ui } from '../store/ui'
import SongActionsMenu from './SongActionsMenu.vue'
import { canCancelProcessing, canProcess, cancelProcessing, copyIntoSongs, hideVocals, processSong } from '../store/songActions'
import DuplicateSongModal from './DuplicateSongModal.vue'
import TrimSongPanel from './TrimSongPanel.vue'
import CopyIntoSongsPanel from './CopyIntoSongsPanel.vue'
import HideVocalsPanel from './HideVocalsPanel.vue'
import SyncArrows from './SyncArrows.vue'
import TimelineNotesPanel from './TimelineNotesPanel.vue'

const store = useShowStore()
const freeNotes = ref('')
const recordingName = ref('')
const duplicateModal = ref<InstanceType<typeof DuplicateSongModal> | null>(null)
const manageAt = ref<{ x: number; y: number } | null>(null)
const dismissedError = ref<string | null>(null)
let saveTimer: number | undefined
let nameTimer: number | undefined

// the 'processing' update can unmount the trim panel before its close event fires, so also close on leaving ready
watch(
  () => store.selectedSong?.status,
  (status) => {
    if (status !== 'ready' && status !== 'recorded') ui.trimming = false
    if (status !== 'recorded' && status !== 'ready') ui.copyingIntoSongs = false
    if (status !== 'ready') ui.hidingVocals = false
  },
)

watch(
  () => store.selectedSong?.id,
  () => {
    ui.trimming = false
    ui.copyingIntoSongs = false
    ui.hidingVocals = false
    freeNotes.value = store.selectedSong?.freeNotes ?? ''
    recordingName.value = store.selectedSong?.name ?? ''
  },
  { immediate: true },
)

// pick up name changes made by other clients, unless we have an unsent edit of our own
watch(
  () => store.selectedSong?.name,
  (name) => {
    if (nameTimer === undefined) recordingName.value = name ?? ''
  },
)

function onNameInput(): void {
  window.clearTimeout(nameTimer)
  const songId = store.selectedSong?.id
  if (!songId) return
  nameTimer = window.setTimeout(async () => {
    nameTimer = undefined
    await api.renameSong(songId, recordingName.value.trim())
  }, 500)
}

function onInput(): void {
  window.clearTimeout(saveTimer)
  const songId = store.selectedSong?.id
  if (!songId) return
  saveTimer = window.setTimeout(() => {
    api.setFreeNotes(songId, freeNotes.value)
  }, 500)
}

const elapsed = computed(() => formatClock(store.recordingElapsedSeconds))

// a take past the processing limit can't be auto-processed (only copied into songs), so the box is forced off
const autoProcess = ref(true)
const processMaxSeconds = computed(() => store.show?.settings.processMaxSeconds ?? 30 * 60)
const tooLongToProcess = computed(() => store.recordingElapsedSeconds > processMaxSeconds.value)

async function stopAndSave(): Promise<void> {
  window.clearTimeout(nameTimer)
  nameTimer = undefined
  await api.stopAndSaveRecording(recordingName.value.trim(), autoProcess.value && !tooLongToProcess.value)
}

async function stopAndDiscard(): Promise<void> {
  if (!window.confirm('Discard this recording? This cannot be undone.')) return
  await api.stopAndDiscardRecording()
}

function toggleManage(e: MouseEvent): void {
  if (manageAt.value) {
    manageAt.value = null
    return
  }
  const r = (e.currentTarget as HTMLElement).getBoundingClientRect()
  manageAt.value = { x: r.right, y: r.bottom + 2 }
}

watch(duplicateModal, (m) => (duplicateModalRef.value = m), { immediate: true })

const isSynced = computed(() => store.show?.sync.targetSongId === store.selectedSong?.id)
const syncPhase = computed(() => (isSynced.value ? store.show?.sync.phase ?? null : null))
const syncColor = computed(() => (syncPhase.value === 'tracking' ? '#3ecf5f' : '#e0c33e'))

function formatClock(seconds: number): string {
  const total = Math.floor(seconds)
  const h = Math.floor(total / 3600)
  const mm = Math.floor((total % 3600) / 60).toString().padStart(h ? 2 : 1, '0')
  return `${h ? `${h}:` : ''}${mm}:${(total % 60).toString().padStart(2, '0')}`
}

const phaseLabel = computed(() => {
  if (syncPhase.value === 'tracking') return 'Tracking'
  const sync = store.show?.sync
  if (sync?.acquireMode === 'acquire-sync-start') return 'Acquiring start'
  if (sync?.acquireLoSeconds == null || sync.acquireHiSeconds == null) return 'Acquiring'
  return `Acquiring ${formatClock(sync.acquireLoSeconds)}–${formatClock(sync.acquireHiSeconds)}`
})

async function toggleSync(): Promise<void> {
  const song = store.selectedSong
  if (!song) return
  if (isSynced.value) {
    await api.stopSync()
  } else {
    await api.startSync(song.id, 'acquire-sync-start')
  }
}
</script>

<template>
  <div class="song-panel" v-if="store.selectedSong">
    <TrimSongPanel
      v-if="ui.trimming && ['ready', 'recorded'].includes(store.selectedSong.status)"
      :key="store.selectedSong.id"
      @close="ui.trimming = false"
    />
    <CopyIntoSongsPanel
      v-else-if="ui.copyingIntoSongs && ['ready', 'recorded'].includes(store.selectedSong.status)"
      :key="store.selectedSong.id"
      @close="ui.copyingIntoSongs = false"
    />
    <HideVocalsPanel
      v-else-if="ui.hidingVocals && store.selectedSong.status === 'ready'"
      :key="store.selectedSong.id"
      @close="ui.hidingVocals = false"
    />
    <template v-else>
    <template v-if="store.selectedSong.status === 'recording'">
      <div class="recording-header">
        <span class="rec-dot" />
        <input v-model="recordingName" class="name-input" placeholder="Song Name" @input="onNameInput" />
        <span class="elapsed">{{ elapsed }}</span>
      </div>
      <div class="recording-actions">
        <button @click="stopAndSave">Stop &amp; Save</button>
        <button @click="stopAndDiscard">Stop &amp; Discard</button>
        <label
          class="auto-process"
          :title="tooLongToProcess ? `Takes over ${processMaxSeconds / 60} minutes can only be copied into songs` : ''"
        >
          <input type="checkbox" :checked="autoProcess && !tooLongToProcess" :disabled="tooLongToProcess" @change="autoProcess = ($event.target as HTMLInputElement).checked" />
          auto-start processing
        </label>
      </div>
    </template>
    <template v-else>
      <div class="title-row">
        <h2 v-if="store.selectedSong.name">{{ store.selectedSong.name }}</h2>
        <h2 v-else class="untitled">(untitled song)</h2>
        <div class="title-actions">
          <button class="rename-btn" data-actions-trigger @click="toggleManage">Manage ▾</button>
        </div>
      </div>
      <div v-if="['ready', 'syncing'].includes(store.selectedSong.status)" class="sync-row">
        <button class="sync-btn" @click="toggleSync">
          {{ isSynced ? 'Unsync' : 'Sync' }}
        </button>
        <button v-if="store.selectedSong.status === 'ready'" class="sync-btn" @click="hideVocals(store.selectedSong)">Hide vocal waves</button>
        <template v-if="isSynced">
          <SyncArrows :color="syncColor" :size="16" />
          <span class="phase-badge" :style="{ color: syncColor, borderColor: syncColor }">
            {{ phaseLabel }}
          </span>
        </template>
      </div>
      <div v-if="store.selectedSong.status === 'recorded'" class="sync-row">
        <button v-if="canProcess(store.selectedSong)" class="sync-btn" @click="processSong(store.selectedSong)">Process</button>
        <button class="sync-btn" @click="copyIntoSongs(store.selectedSong)">Copy into songs</button>
        <span v-if="!canProcess(store.selectedSong)" class="note">
          Over {{ processMaxSeconds / 60 }} minutes: can only be copied into songs
        </span>
      </div>
      <div v-else-if="store.selectedSong.status === 'queued'" class="sync-row">
        <span class="note">Queued for processing</span>
        <button class="sync-btn" @click="cancelProcessing(store.selectedSong)">Cancel</button>
      </div>
    </template>
    <p v-if="store.selectedSong.status === 'processing'">
      {{ Math.round((store.selectedSong.processingProgress ?? 0) * 100) }}% done<template v-if="store.selectedSong.processingMessage">, {{ store.selectedSong.processingMessage }}</template>
      <button v-if="canCancelProcessing(store.selectedSong)" class="sync-btn" @click="cancelProcessing(store.selectedSong)">Cancel</button>
    </p>
    <p v-if="store.selectedSong.processingError && store.selectedSong.processingError !== dismissedError" class="error">
      {{ store.selectedSong.processingError }}
      <button class="dismiss-btn" @click="dismissedError = store.selectedSong.processingError">Dismiss</button>
    </p>
    <textarea v-model="freeNotes" placeholder="Free notes for this song…" @input="onInput" />
    <TimelineNotesPanel v-if="['recording', 'recorded', 'ready', 'syncing'].includes(store.selectedSong.status)" />
    </template>
  </div>
  <div class="song-panel empty" v-else>Select a song</div>
  <DuplicateSongModal ref="duplicateModal" />
  <SongActionsMenu v-if="manageAt && store.selectedSong" :song="store.selectedSong" :x="manageAt.x" align-right :y="manageAt.y" @close="manageAt = null" />
</template>

<style scoped>
.song-panel {
  display: flex;
  flex-direction: column;
  padding: 0.5rem 1rem;
  overflow-y: auto;
}
.song-panel.empty {
  color: #777;
}
h2 {
  margin: 0 0 0.4rem;
  font-size: 1.1rem;
}
.title-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
}
.title-row h2 {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.title-actions {
  display: flex;
  gap: 0.4rem;
  flex-shrink: 0;
}
.rename-btn {
  flex-shrink: 0;
  font-size: 0.8rem;
  padding: 0.2rem 0.6rem;
}
.delete-btn {
  flex-shrink: 0;
  font-size: 0.8rem;
  padding: 0.2rem 0.6rem;
  color: #e05050;
  border-color: #5a2a2a;
}
.cancel-btn {
  flex-shrink: 0;
  font-size: 0.8rem;
  padding: 0.2rem 0.6rem;
}
.sync-row {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  margin-bottom: 0.4rem;
}
.sync-btn {
  flex-shrink: 0;
  font-size: 0.8rem;
  padding: 0.2rem 0.6rem;
}
.phase-badge {
  flex-shrink: 0;
  font-size: 0.75rem;
  padding: 0.1rem 0.5rem;
  border: 1px solid;
  border-radius: 1rem;
}
.untitled {
  color: #777;
}
.note {
  font-size: 0.85rem;
  color: #aaa;
}
.auto-process {
  display: flex;
  align-items: center;
  gap: 0.3rem;
  font-size: 0.85rem;
  margin-left: 0.4rem;
}
textarea {
  flex: none;
  height: 64px;
  margin-bottom: 0.5rem;
  resize: none;
  background: #1c1c1c;
  color: inherit;
  border: 1px solid #333;
  padding: 0.5rem;
}
.error {
  color: #e05050;
}
.recording-header {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  margin-bottom: 0.4rem;
}
.name-input {
  flex-shrink: 0;
  font-size: 1.1rem;
  background: #1c1c1c;
  color: inherit;
  border: 1px solid #333;
  padding: 0.3rem 0.5rem;
  margin-bottom: 0.5rem;
}
.recording-header .name-input {
  flex: 1;
}
.elapsed {
  font-family: monospace;
  color: #ccc;
}
.recording-actions {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  margin-bottom: 0.6rem;
}
.rec-dot {
  width: 10px;
  height: 10px;
  border-radius: 50%;
  background: #e04040;
  flex-shrink: 0;
  animation: pulse 1s infinite;
}
@keyframes pulse {
  50% {
    opacity: 0.3;
  }
}
</style>
