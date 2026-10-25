import { nextTick, shallowRef } from 'vue'
import { api } from '../api'
import { useShowStore } from './show'
import { ui } from './ui'
import type { SongSummary } from '../types'

// set by SongPanel, which hosts the duplicate modal
export const duplicateModal = shallowRef<{ openModal(songId: string, songName: string): void } | null>(null)

export function canDuplicate(song: SongSummary): boolean {
  return ['ready', 'syncing'].includes(song.status)
}

export function canTrim(song: SongSummary): boolean {
  return song.status === 'ready'
}

export function duplicateTitle(song: SongSummary): string {
  return canDuplicate(song) ? '' : 'Song must be ready to duplicate'
}

export function trimTitle(song: SongSummary): string {
  if (canTrim(song)) return ''
  return song.status === 'syncing' ? 'Stop syncing to trim' : 'Song must be ready to trim'
}

export async function renameSong(song: SongSummary): Promise<void> {
  const name = window.prompt('Rename song', song.name)?.trim()
  if (!name || name === song.name) return
  await api.renameSong(song.id, name)
}

export function duplicateSong(song: SongSummary): void {
  duplicateModal.value?.openModal(song.id, song.name)
}

export async function trimSong(song: SongSummary): Promise<void> {
  if (!song.durationSeconds || !canTrim(song)) return
  const store = useShowStore()
  if (store.selectedSongId !== song.id) {
    await store.selectSong(song.id)
    await nextTick()
  }
  ui.trimming = true
}

export async function deleteSong(song: SongSummary): Promise<void> {
  if (!window.confirm(`Delete "${song.name}"? This cannot be undone.`)) return
  await api.deleteSong(song.id)
}
