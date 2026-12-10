import { reactive } from 'vue'

export const SMALL_MAX_WIDTH = 768

const query = window.matchMedia(`(max-width: ${SMALL_MAX_WIDTH}px)`)

export const ui = reactive({
  isSmall: query.matches,
  menuOpen: false,
  // trim panel open for the selected song
  trimming: false,
  // seconds removed from start/end while the trim panel is open; null otherwise
  trimPreview: null as { start: number; end: number } | null,
  // copy-into-songs panel open for the selected (recorded) song
  copyingIntoSongs: false,
  // ranges (seconds from song start) while the copy-into-songs panel is open; null otherwise. Drawn as colored spans.
  copyIntoSongsPreview: null as { start: number; end: number; color: string; open?: 'start' | 'end' }[] | null,
  // hide-vocal-waves panel open for the selected (ready) song
  hidingVocals: false,
  // draft ranges while the hide-vocal-waves panel is open; null otherwise. Drawn as colored spans over the vocal lane.
  // right-drag on the timeline while the panel is open: live range being drawn (seconds), and queue of finished ones
  // for the panel to turn into rows
  hideVocalsDrag: null as { start: number; end: number } | null,
  hideVocalsAdded: [] as { start: number; end: number }[],
  hideVocalsRowCount: 0, // rows in the panel, so the drag overlay can use the color the next row will get
  hideVocalsPreview: null as { index: number; start: number; end: number; color: string; open?: 'start' | 'end' }[] | null,
  // edge dragged on an existing range's span; the panel applies it to its row
  hideVocalsEdit: null as { index: number; field: 'start' | 'end'; value: number } | null,
})

query.addEventListener('change', (e) => {
  ui.isSmall = e.matches
  if (!e.matches) ui.menuOpen = false
})
window.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') ui.menuOpen = false
})
