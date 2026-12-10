<script setup lang="ts">
import { nextTick, onMounted, onUnmounted, ref } from 'vue'
import {
  canCopyIntoSongs,
  canDuplicate,
  canProcess,
  canTrim,
  cancelProcessing,
  canCancelProcessing,
  copyIntoSongs,
  copyIntoSongsTitle,
  canHideVocals,
  deleteSong,
  hideVocals,
  hideVocalsTitle,
  duplicateSong,
  duplicateTitle,
  processSong,
  processTitle,
  renameSong,
  trimSong,
  trimTitle,
} from '../store/songActions'
import type { SongSummary } from '../types'

// Popup list of song actions at (x, y), nudged to stay on screen. Closes on pick, outside press, or Escape.
const props = defineProps<{ song: SongSummary; x: number; y: number; alignRight?: boolean }>()
const emit = defineEmits<{ close: [] }>()

const menu = ref<HTMLElement | null>(null)
const pos = ref({ x: props.x, y: props.y })

function run(fn: (song: SongSummary) => unknown): void {
  emit('close')
  fn(props.song)
}

function onPointerDown(e: PointerEvent): void {
  if (!menu.value?.contains(e.target as Node) && !(e.target as Element).closest?.('[data-actions-trigger]')) emit('close')
}
function onKeyDown(e: KeyboardEvent): void {
  if (e.key === 'Escape') emit('close')
}

onMounted(() => {
  window.addEventListener('pointerdown', onPointerDown, true)
  window.addEventListener('keydown', onKeyDown)
  nextTick(() => {
    const el = menu.value
    if (!el) return
    const left = props.alignRight ? props.x - el.offsetWidth : props.x
    pos.value = {
      x: Math.max(0, Math.min(left, window.innerWidth - el.offsetWidth)),
      y: Math.max(0, Math.min(props.y, window.innerHeight - el.offsetHeight)),
    }
  })
})
onUnmounted(() => {
  window.removeEventListener('pointerdown', onPointerDown, true)
  window.removeEventListener('keydown', onKeyDown)
})
</script>

<template>
  <Teleport to="body">
    <div ref="menu" class="song-actions" :style="{ left: `${pos.x}px`, top: `${pos.y}px` }" @contextmenu.prevent>
      <button @click="run(renameSong)">Rename</button>
      <template v-if="song.status === 'recorded'">
        <button :disabled="!canProcess(song)" :title="processTitle(song)" @click="run(processSong)">Process</button>
        <button class="copy" :disabled="!canCopyIntoSongs(song)" @click="run(copyIntoSongs)">Copy into songs</button>
        <button class="trim" :disabled="!canTrim(song)" :title="trimTitle(song)" @click="run(trimSong)">Trim</button>
      </template>
      <button v-else-if="canCancelProcessing(song)" @click="run(cancelProcessing)">Cancel processing</button>
      <template v-else>
        <button :disabled="!canDuplicate(song)" :title="duplicateTitle(song)" @click="run(duplicateSong)">Duplicate</button>
        <button class="copy" :disabled="!canCopyIntoSongs(song)" :title="copyIntoSongsTitle(song)" @click="run(copyIntoSongs)">Copy into songs</button>
        <button class="hide-vocals" :disabled="!canHideVocals(song)" :title="hideVocalsTitle(song)" @click="run(hideVocals)">Hide vocal waves</button>
        <button class="trim" :disabled="!canTrim(song)" :title="trimTitle(song)" @click="run(trimSong)">Trim</button>
      </template>
      <button class="delete" @click="run(deleteSong)">Delete</button>
    </div>
  </Teleport>
</template>

<style scoped>
.song-actions {
  position: fixed;
  z-index: 1000;
  display: flex;
  flex-direction: column;
  min-width: 8rem;
  padding: 0.25rem 0;
  background: #16161a;
  border: 1px solid #444;
  border-radius: 6px;
  box-shadow: 0 4px 16px #000;
}
button {
  width: 100%;
  box-sizing: border-box;
  text-align: left;
  white-space: nowrap;
  font-size: 0.92rem;
  padding: 0.45rem 0.8rem;
  background: none;
  border: none;
}
button:hover:not(:disabled) {
  background: #2a2a2a;
}
button:disabled {
  opacity: 0.4;
}
.trim {
  color: #e8933a;
}
.copy {
  color: #3ad0e8;
}
.hide-vocals {
  color: #7b9bc9;
}
.delete {
  color: #e05050;
}
</style>
