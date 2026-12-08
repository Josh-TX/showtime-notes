import { defineStore } from 'pinia'
import { api } from '../api'
import { ws } from '../ws'
import { setCaptureGainDb } from '../audio/capture'
import { bumpAudioVersion, playerStop, songPlayer } from '../audio/songPlayer'
import type { ConfidenceBar, Song, ShowInfo, SongSummary, SyncCandidate, SyncPhase, Waveform } from '../types'

const LIVE_PEAKS_PER_SECOND = 50
const HAS_AUDIO_STATUSES = new Set(['ready', 'syncing', 'recorded'])
// A live take is drawn for at least its last RECORDING_VIEW_SECONDS; older peaks are dropped in batches (so the
// drawn trace doesn't shift on every chunk) once the kept span passes RECORDING_TRIM_SECONDS.
const RECORDING_VIEW_SECONDS = 10 * 60
const RECORDING_TRIM_SECONDS = 15 * 60

function anchorFromSync(sync: { anchorRefSeconds: number | null; wallclockMs: number | null }) {
  return sync.anchorRefSeconds !== null && sync.wallclockMs !== null
    ? { refSeconds: sync.anchorRefSeconds, wallclockMs: sync.wallclockMs }
    : null
}

export const useShowStore = defineStore('show', {
  state: () => ({
    deviceName: '',
    connected: false,
    show: null as ShowInfo | null,
    selectedSongId: null as string | null,
    selectedSong: null as Song | null,
    waveform: null as Waveform | null,
    recordingPeaks: [] as number[], // the newest peaks of the live take; the older ones were dropped
    recordingPeaksOffset: 0, // how many peaks (from the take's start) precede recordingPeaks[0]
    positionAnchor: null as { refSeconds: number; wallclockMs: number } | null,
    confidenceBars: [] as ConfidenceBar[],
    snapshotWallclockMs: null as number | null,
    bestCandidates: [] as SyncCandidate[],
    passingBarIndex: null as number | null,
    syncPhase: null as SyncPhase | null,
    loudness: 0,
    clipLevel: 0 as 0 | 1 | 2,
    isListener: false,
    wantsLiveAudio: false,
  }),
  getters: {
    // Latest time a note may sit at: the song end, or the recorded length so far while recording.
    recordingElapsedSeconds(state): number {
      return (state.recordingPeaksOffset + state.recordingPeaks.length) / LIVE_PEAKS_PER_SECOND
    },
    maxNoteSeconds(): number {
      const song = this.selectedSong
      if (!song) return 0
      if (song.status === 'recording') return this.recordingElapsedSeconds
      return song.durationSeconds ?? 0
    },
  },
  actions: {
    connect(deviceName: string): void {
      this.deviceName = deviceName
      ws.on('show_update', (payload: ShowInfo) => {
        this.show = payload
        setCaptureGainDb(payload.settings.inputGainDb)
        if (payload.listener.deviceName !== deviceName) this.isListener = false
        if (this.selectedSongId && !payload.songs.some((s) => s.id === this.selectedSongId)) {
          this.selectedSongId = null
          this.selectedSong = null
          this.waveform = null
          this.recordingPeaks = []
          this.recordingPeaksOffset = 0
        }
        if (payload.sync.targetSongId !== this.selectedSongId) {
          this.positionAnchor = null
          this.confidenceBars = []
          this.snapshotWallclockMs = null
          this.bestCandidates = []
          this.passingBarIndex = null
          this.syncPhase = null
        } else {
          this.positionAnchor = anchorFromSync(payload.sync)
          this.confidenceBars = payload.sync.bars
          this.snapshotWallclockMs = payload.sync.wallclockMs
          this.bestCandidates = payload.sync.bestCandidates
          this.passingBarIndex = payload.sync.passingBarIndex
          this.syncPhase = payload.sync.phase
        }
      })
      ws.on('song_update', (payload: Song) => this._onSongUpdate(payload))
      ws.on('recording_peaks', (payload: { songId: string; peaks: number[] }) => {
        if (payload.songId !== this.selectedSongId) return
        this.recordingPeaks.push(...payload.peaks)
        const keep = RECORDING_VIEW_SECONDS * LIVE_PEAKS_PER_SECOND
        if (this.recordingPeaks.length > RECORDING_TRIM_SECONDS * LIVE_PEAKS_PER_SECOND) {
          const drop = this.recordingPeaks.length - keep
          this.recordingPeaks.splice(0, drop)
          this.recordingPeaksOffset += drop
        }
      })
      ws.on(
        'sync_update',
        (payload: {
          targetSongId: string
          phase: SyncPhase
          anchorRefSeconds: number | null
          wallclockMs: number | null
          bars: ConfidenceBar[]
          bestCandidates: SyncCandidate[]
          passingBarIndex: number | null
        }) => {
          if (payload.targetSongId !== this.selectedSongId) return
          this.positionAnchor = anchorFromSync(payload)
          this.confidenceBars = payload.bars
          this.snapshotWallclockMs = payload.wallclockMs
          this.bestCandidates = payload.bestCandidates
          this.passingBarIndex = payload.passingBarIndex
          this.syncPhase = payload.phase
        },
      )
      ws.on('loudness', (payload: { level: number; clipLevel: 0 | 1 | 2 }) => {
        this.loudness = payload.level
        this.clipLevel = payload.clipLevel
      })
      ws.connect(deviceName)
      this.connected = true
      api.getState().then((state) => {
        this.show = state
        setCaptureGainDb(state.settings.inputGainDb)
      })
    },

    _onSongUpdate(song: Song): void {
      if (this.show) {
        const idx = this.show.songs.findIndex((s) => s.id === song.id)
        const summary: SongSummary = {
          id: song.id,
          name: song.name,
          status: song.status,
          cancellableProcessing: song.cancellableProcessing,
          durationSeconds: song.durationSeconds,
        }
        if (idx >= 0) this.show.songs[idx] = summary
      }
      // audio gets rewritten while a (re)process runs, so stop playback even if another song is selected here
      if (song.status === 'processing') {
        if (songPlayer.songId === song.id) playerStop()
        bumpAudioVersion(song.id)
      }
      if (this.selectedSongId === song.id) {
        // peaks/beats get rewritten too, so drop them and refetch once it's ready
        if (song.status === 'processing') this.waveform = null
        const hadAudio = this.waveform !== null
        this.selectedSong = song
        if (!hadAudio && HAS_AUDIO_STATUSES.has(song.status)) {
          api.getWaveform(song.id).then((w) => (this.waveform = w))
        }
        if (song.status !== 'recording') {
          this.recordingPeaks = []
          this.recordingPeaksOffset = 0
        }
      }
    },

    async selectSong(id: string): Promise<void> {
      this.selectedSongId = id
      if (this.show?.sync.targetSongId === id) {
        this.positionAnchor = anchorFromSync(this.show.sync)
        this.confidenceBars = this.show.sync.bars
        this.snapshotWallclockMs = this.show.sync.wallclockMs
        this.bestCandidates = this.show.sync.bestCandidates
        this.passingBarIndex = this.show.sync.passingBarIndex
        this.syncPhase = this.show.sync.phase
      } else {
        this.positionAnchor = null
        this.confidenceBars = []
        this.snapshotWallclockMs = null
        this.bestCandidates = []
        this.passingBarIndex = null
        this.syncPhase = null
      }
      this.waveform = null
      this.recordingPeaks = []
      this.recordingPeaksOffset = 0
      this.selectedSong = await api.getSong(id)
      if (HAS_AUDIO_STATUSES.has(this.selectedSong.status)) {
        this.waveform = await api.getWaveform(id)
      } else if (this.selectedSong.status === 'recording') {
        const { offset, peaks } = await api.getRecordingPeaks(id)
        this.recordingPeaksOffset = offset
        this.recordingPeaks = peaks
      }
    },

    becomeListener(): void {
      ws.send('become_listener')
      this.isListener = true
    },
    releaseListener(): void {
      ws.send('release_listener')
      this.isListener = false
    },
    setLiveAudioSubscription(wanted: boolean): void {
      this.wantsLiveAudio = wanted
      ws.send('set_live_audio_subscription', { wanted })
    },
  },
})
