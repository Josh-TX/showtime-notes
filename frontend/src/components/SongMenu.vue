<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { api } from '../api'
import { useShowStore } from '../store/show'
import { ui } from '../store/ui'
import SyncArrows from './SyncArrows.vue'
import NewRecordingModal from './NewRecordingModal.vue'
import SongActionsMenu from './SongActionsMenu.vue'
import ProcessingGears from './ProcessingGears.vue'
import type { SongSummary } from '../types'

const store = useShowStore()
// transitions only run for user-driven open/close, not when crossing the small breakpoint
const animate = ref(false)
watch(() => ui.isSmall, () => (animate.value = false), { flush: 'sync' })
watch(() => ui.menuOpen, () => (animate.value = true), { flush: 'sync' })
const ctx = ref<{ song: SongSummary; x: number; y: number } | null>(null)
const setlistSongs = computed(() => (store.show?.songs ?? []).filter((s) => s.status !== 'recorded'))
const rawTakes = computed(() => (store.show?.songs ?? []).filter((s) => s.status === 'recorded'))
const recModal = ref<InstanceType<typeof NewRecordingModal> | null>(null)

function select(song: SongSummary): void {
  store.selectSong(song.id)
  ui.menuOpen = false
}

const listEl = ref<HTMLElement | null>(null)
const dragId = ref<string | null>(null)
const overId = ref<string | null>(null)
const overAfter = ref(false)
const ghost = ref({ x: 0, y: 0, w: 0, h: 0, grabX: 0, grabY: 0 })
const dragSong = computed(() => store.show?.songs.find((s) => s.id === dragId.value) ?? null)

// Pointer-based reorder (like note drag): native HTML5 drag is blocked globally.
function startDrag(e: PointerEvent, song: SongSummary): void {
  if (e.button !== 0) return
  e.preventDefault()
  dragId.value = song.id
  const r = (e.currentTarget as HTMLElement).closest('.song-row')!.getBoundingClientRect()
  ghost.value = { x: e.clientX, y: e.clientY, w: r.width, h: r.height, grabX: e.clientX - r.left, grabY: e.clientY - r.top }
  window.addEventListener('pointermove', onPointerMove)
  window.addEventListener('pointerup', onPointerUp)
  window.addEventListener('pointercancel', endDrag)
  window.addEventListener('keydown', onKeyDown)
}

function onPointerMove(e: PointerEvent): void {
  ghost.value.x = e.clientX
  ghost.value.y = e.clientY
  const rows = listEl.value?.querySelectorAll<HTMLElement>('.song-row:not(.raw)') ?? []
  overId.value = null
  for (const row of rows) {
    const r = row.getBoundingClientRect()
    if (e.clientY >= r.top && e.clientY < r.bottom) {
      overId.value = row.dataset.id ?? null
      overAfter.value = e.clientY > r.top + r.height / 2
      return
    }
  }
}

function onKeyDown(e: KeyboardEvent): void {
  if (e.key === 'Escape') endDrag()
}

function endDrag(): void {
  window.removeEventListener('pointermove', onPointerMove)
  window.removeEventListener('pointerup', onPointerUp)
  window.removeEventListener('pointercancel', endDrag)
  window.removeEventListener('keydown', onKeyDown)
  dragId.value = overId.value = null
}

function onPointerUp(): void {
  const from = dragId.value
  const target = overId.value
  const after = overAfter.value
  endDrag()
  if (!from || !target || !store.show) return
  const ids = store.show.songs.map((s) => s.id).filter((id) => id !== from)
  const idx = ids.indexOf(target)
  if (idx < 0) return
  ids.splice(after ? idx + 1 : idx, 0, from)
  if (ids.every((id, i) => id === store.show!.songs[i].id)) return
  const byId = new Map(store.show.songs.map((s) => [s.id, s]))
  store.show.songs = ids.map((id) => byId.get(id)!)
  api.reorderSongs(ids)
}

function formatDuration(seconds: number | null): string {
  const total = Math.floor(seconds ?? 0)
  const h = Math.floor(total / 3600)
  const mm = Math.floor((total % 3600) / 60)
  const ss = total % 60
  return `${h ? `${h}:${mm.toString().padStart(2, '0')}` : mm}:${ss.toString().padStart(2, '0')}`
}

function targetSyncColor(): string {
  return store.show?.sync.phase === 'tracking' ? '#3ecf5f' : '#e0c33e'
}
</script>

<template>
  <div class="song-menu" :class="{ small: ui.isSmall, open: ui.menuOpen, animate }">
    <div class="backdrop" @click="ui.menuOpen = false" />
    <div class="menu-panel">
    <div ref="listEl" class="song-list" :class="{ reordering: dragId }">
      <div
        v-for="song in setlistSongs"
        :key="song.id"
        class="song-row"
        :class="{
          selected: song.id === store.selectedSongId,
          dragging: song.id === dragId,
          'drop-before': song.id === overId && !overAfter && dragId !== song.id,
          'drop-after': song.id === overId && overAfter && dragId !== song.id,
        }"
        :data-id="song.id"
        @contextmenu.prevent="ctx = { song, x: $event.clientX, y: $event.clientY }"
      >
        <div class="song-main" @click="select(song)">
          <span v-if="song.name" class="name">{{ song.name }}</span>
          <span v-else class="name untitled">(untitled song)</span>
          <span v-if="song.status === 'recording'" class="rec-dot" />
          <ProcessingGears v-else-if="song.status === 'processing'" :size="16" />
          <span v-else-if="song.status === 'queued'" class="queued" title="Queued for processing">queued</span>
          <SyncArrows v-else-if="song.id === store.show?.sync.targetSongId" :color="targetSyncColor()" :size="16" />
        </div>
        <span class="drag-handle" title="Drag to reorder" @pointerdown="startDrag($event, song)">⠿</span>
      </div>
      <div class="new-rec-row">
        <span class="new-rec-link" @click="recModal?.openModal()">New Recording</span>
      </div>
      <template v-if="rawTakes.length">
        <div class="section-heading">Raw takes</div>
        <div
          v-for="song in rawTakes"
          :key="song.id"
          class="song-row raw"
          :class="{ selected: song.id === store.selectedSongId }"
          :data-id="song.id"
          @contextmenu.prevent="ctx = { song, x: $event.clientX, y: $event.clientY }"
        >
          <div class="song-main" @click="select(song)">
            <span v-if="song.name" class="name">{{ song.name }}</span>
            <span v-else class="name untitled">(untitled song)</span>
            <span class="duration">{{ formatDuration(song.durationSeconds) }}</span>
          </div>
        </div>
      </template>
    </div>
    </div>
    <SongActionsMenu v-if="ctx" :song="ctx.song" :x="ctx.x" :y="ctx.y" @close="ctx = null" />
    <NewRecordingModal ref="recModal" hide-button />
    <div
      v-if="dragSong"
      class="song-row ghost"
      :class="{ selected: dragSong.id === store.selectedSongId }"
      :style="{ left: ghost.x - ghost.grabX + 'px', top: ghost.y - ghost.grabY + 'px', width: ghost.w + 'px', height: ghost.h + 'px' }"
    >
      <div class="song-main">
        <span v-if="dragSong.name" class="name">{{ dragSong.name }}</span>
        <span v-else class="name untitled">(untitled song)</span>
      </div>
      <span class="drag-handle">⠿</span>
    </div>
  </div>
</template>

<style scoped>
.song-menu {
  display: flex;
  flex-direction: column;
  border-right: 1px solid #333;
  overflow: hidden;
}
.menu-panel {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-height: 0;
}
.backdrop {
  display: none;
}
.song-menu.small {
  position: fixed;
  inset: 0;
  z-index: 500;
  border-right: none;
  overflow: visible;
  pointer-events: none;
  visibility: hidden;
}
.song-menu.small.animate {
  transition: visibility 0s linear 200ms;
}
.song-menu.small.open {
  pointer-events: auto;
  visibility: visible;
  transition-delay: 0s;
}
.song-menu.small .backdrop {
  display: block;
  position: absolute;
  inset: 0;
  background: rgba(0, 0, 0, 0.6);
  opacity: 0;
}
.song-menu.animate .backdrop {
  transition: opacity 200ms;
}
.song-menu.small.open .backdrop {
  opacity: 1;
}
.song-menu.small .menu-panel {
  position: absolute;
  top: 0;
  bottom: 0;
  left: 0;
  width: 75%;
  flex: none;
  background: #111;
  border-right: 1px solid #333;
  transform: translateX(-100%);
}
.song-menu.animate .menu-panel {
  transition: transform 200ms;
}
.song-menu.small.open .menu-panel {
  transform: none;
}
.song-list {
  display: flex;
  flex-direction: column;
  flex: 1;
  overflow-y: auto;
}
.song-row {
  position: relative;
  display: flex;
  align-items: stretch;
  border-bottom: 1px solid #2a2a2a;
}
.song-row.selected {
  background: #26374a;
}
.song-main {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 0.4rem;
  padding: 0.5rem 0 0.5rem 0.5rem;
  cursor: pointer;
}
.song-list:not(.reordering) .song-row:not(.selected) .song-main:hover {
  background: #2a2a2a;
}
.song-row.ghost {
  position: fixed;
  pointer-events: none;
  z-index: 1000;
  box-sizing: border-box;
  background: rgba(17, 17, 17, 0.5);
  border: 1px solid rgba(68, 68, 68, 0.5);
}
.song-row.ghost.selected {
  background: rgba(38, 55, 74, 0.5);
}
.song-row.dragging {
  opacity: 0.4;
}
.song-row.drop-before::before,
.song-row.drop-after::after {
  content: '';
  position: absolute;
  left: 0;
  right: 0;
  height: 2px;
  background: #6aa9ff;
  z-index: 1;
}
.song-row.drop-before::before {
  top: 0;
}
.song-row.drop-after::after {
  bottom: 0;
}
.drag-handle {
  cursor: grab;
  color: #888;
  padding: 0 0.5rem 0 7px;
  display: flex;
  align-items: center;
  user-select: none;
  touch-action: none;
}
.drag-handle:hover {
  color: #ddd;
}
.name {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.untitled {
  color: #777;
}
.rec-dot {
  width: 10px;
  height: 10px;
  border-radius: 50%;
  background: #e04040;
  display: inline-block;
  animation: pulse 1s infinite;
}
@keyframes pulse {
  50% {
    opacity: 0.3;
  }
}
.section-heading {
  padding: 0.4rem 0.5rem 0.2rem;
  font-size: 0.75rem;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  color: #888;
  border-bottom: 1px solid #2a2a2a;
}
.duration,
.queued {
  font-size: 0.75rem;
  color: #888;
  padding-right: 0.5rem;
}
.new-rec-row {
  display: flex;
  justify-content: flex-end;
  padding: 0.5rem;
}
.new-rec-link {
  color: #6aa9ff;
  cursor: pointer;
}
.new-rec-link:hover {
  text-decoration: underline;
}
</style>
