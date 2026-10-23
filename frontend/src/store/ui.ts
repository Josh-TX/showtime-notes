import { reactive } from 'vue'

export const SMALL_MAX_WIDTH = 768

const query = window.matchMedia(`(max-width: ${SMALL_MAX_WIDTH}px)`)

export const ui = reactive({
  isSmall: query.matches,
  menuOpen: false,
})

query.addEventListener('change', (e) => {
  ui.isSmall = e.matches
  if (!e.matches) ui.menuOpen = false
})
window.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') ui.menuOpen = false
})
