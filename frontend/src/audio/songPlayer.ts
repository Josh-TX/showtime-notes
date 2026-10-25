import { reactive } from 'vue'
import { api } from '../api'

export type PlayerSpeed = 1 | 2 | 3 | 4
export type Stem = 'original' | 'vocals' | 'novocals'

// Client-local song playback (not server state). One <audio> element, source swapped per song/stem.
export const songPlayer = reactive({
  songId: null as string | null,
  stem: 'original' as Stem,
  playing: false,
  position: 0,
  speed: 1 as PlayerSpeed,
})

const audio = new Audio()
audio.preload = 'auto'

// Visual-only position glide after a seek (audio itself jumps immediately)
let glide: { from: number; to: number; start: number; ms: number } | null = null

audio.addEventListener('timeupdate', () => {
  if (!glide) songPlayer.position = audio.currentTime
})
audio.addEventListener('ended', () => {
  songPlayer.playing = false
  glide = null
  songPlayer.position = audio.currentTime
})
audio.addEventListener('pause', () => {
  songPlayer.playing = false
})
audio.addEventListener('play', () => {
  songPlayer.playing = true
})

// rAF-smooth position while playing (timeupdate only fires ~4Hz)
function poll(): void {
  if (glide) {
    const t = Math.min(1, (performance.now() - glide.start) / glide.ms)
    songPlayer.position = glide.from + (glide.to - glide.from) * t
    if (t >= 1) glide = null
  } else if (songPlayer.playing) songPlayer.position = audio.currentTime
  requestAnimationFrame(poll)
}
requestAnimationFrame(poll)

// bumped whenever a song's audio is rewritten (trim/reprocess); the query param defeats the browser's media cache
const audioVersions = new Map<string, number>()
export function bumpAudioVersion(songId: string): void {
  audioVersions.set(songId, (audioVersions.get(songId) ?? 0) + 1)
}

function load(songId: string, stem: Stem, position: number, resume: boolean): void {
  audio.src = `${api.audioUrl(songId, stem)}?v=${audioVersions.get(songId) ?? 0}`
  const onReady = () => {
    audio.currentTime = position
    if (resume) void audio.play()
  }
  audio.addEventListener('loadedmetadata', onReady, { once: true })
  audio.load()
}

export function playerStop(): void {
  glide = null
  audio.pause()
  audio.removeAttribute('src')
  audio.load()
  songPlayer.songId = null
  songPlayer.playing = false
  songPlayer.position = 0
}

function atEnd(): boolean {
  return Number.isFinite(audio.duration) && audio.currentTime >= audio.duration - 0.05
}

export function playerPlay(songId: string): void {
  if (songPlayer.songId !== songId) {
    songPlayer.songId = songId
    songPlayer.position = 0
    load(songId, songPlayer.stem, 0, true)
    return
  }
  // restart from 0 after reaching the end
  if (atEnd()) audio.currentTime = 0
  void audio.play()
}

export function playerPause(): void {
  audio.pause()
}

export function playerSeek(songId: string, seconds: number, smoothMs = 0): void {
  const sameSong = songPlayer.songId === songId
  glide = smoothMs > 0 && sameSong ? { from: songPlayer.position, to: seconds, start: performance.now(), ms: smoothMs } : null
  if (!glide) songPlayer.position = seconds
  if (songPlayer.songId !== songId) {
    songPlayer.songId = songId
    load(songId, songPlayer.stem, seconds, false)
    return
  }
  audio.currentTime = seconds
  // seeking to the end stops playback there
  if (atEnd()) {
    audio.pause()
    if (!glide) songPlayer.position = audio.currentTime
  }
}

export function playerSetStem(stem: Stem): void {
  if (songPlayer.stem === stem) return
  songPlayer.stem = stem
  if (!songPlayer.songId) return
  load(songPlayer.songId, stem, audio.currentTime, songPlayer.playing)
}

export function playerSetSpeed(speed: PlayerSpeed): void {
  songPlayer.speed = speed
  // defaultPlaybackRate survives src reloads (stem switch / song change); playbackRate alone is reset by load()
  audio.defaultPlaybackRate = speed
  audio.playbackRate = speed
}
