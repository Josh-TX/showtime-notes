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
  return song.status === 'ready' || song.status === 'recorded'
}

// recorded songs get process / copy-into-songs / trim; processed ones get duplicate / copy-into-songs / trim
export function canProcess(song: SongSummary): boolean {
  const max = useShowStore().show?.settings.processMaxSeconds ?? 0
  return song.status === 'recorded' && (song.durationSeconds ?? 0) <= max
}

export function processTitle(song: SongSummary): string {
  return canProcess(song) ? '' : 'Too long to process; copy it into songs instead'
}

export function canCopyIntoSongs(song: SongSummary): boolean {
  return (song.status === 'recorded' || song.status === 'ready') && !!song.durationSeconds
}

export function copyIntoSongsTitle(song: SongSummary): string {
  if (canCopyIntoSongs(song)) return ''
  return song.status === 'syncing' ? 'Stop syncing to copy into songs' : 'Song must be recorded or ready to copy into songs'
}

export function canHideVocals(song: SongSummary): boolean {
  return song.status === 'ready' && !!song.durationSeconds
}

export function hideVocalsTitle(song: SongSummary): string {
  if (canHideVocals(song)) return ''
  return song.status === 'syncing' ? 'Stop syncing to hide vocal waves' : 'Song must be ready to hide vocal waves'
}

export async function hideVocals(song: SongSummary): Promise<void> {
  if (!canHideVocals(song)) return
  const store = useShowStore()
  if (store.selectedSongId !== song.id) {
    await store.selectSong(song.id)
    await nextTick()
  }
  ui.hidingVocals = true
}

export function duplicateTitle(song: SongSummary): string {
  return canDuplicate(song) ? '' : 'Song must be ready to duplicate'
}

export function trimTitle(song: SongSummary): string {
  if (canTrim(song)) return ''
  return song.status === 'syncing' ? 'Stop syncing to trim' : 'Song must be recorded or ready to trim'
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

export async function processSong(song: SongSummary): Promise<void> {
  if (canProcess(song)) await api.processSong(song.id)
}

export function canCancelProcessing(song: SongSummary): boolean {
  return song.status === 'queued' || (song.status === 'processing' && song.cancellableProcessing)
}

export async function cancelProcessing(song: SongSummary): Promise<void> {
  if (!window.confirm(`Cancel processing "${song.name}"?${song.status === 'processing' ? ' Progress will be lost.' : ''}`)) return
  await api.cancelProcessing(song.id)
}

export async function copyIntoSongs(song: SongSummary): Promise<void> {
  if (!canCopyIntoSongs(song)) return
  const store = useShowStore()
  if (store.selectedSongId !== song.id) {
    await store.selectSong(song.id)
    await nextTick()
  }
  ui.copyingIntoSongs = true
}

export async function deleteSong(song: SongSummary): Promise<void> {
  if (!window.confirm(`Delete "${song.name}"? This cannot be undone.`)) return
  try {
    await api.deleteSong(song.id)
  } catch (err) {
    window.alert(err instanceof Error ? err.message.replace(/^.*failed: \d+ /, '') : String(err))
  }
}
