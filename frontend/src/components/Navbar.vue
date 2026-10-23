<script setup lang="ts">
import { ref } from 'vue'
import SyncIndicator from './SyncIndicator.vue'
import ListenerIndicator from './ListenerIndicator.vue'
import NewRecordingModal from './NewRecordingModal.vue'
import SettingsModal from './SettingsModal.vue'
import { ui } from '../store/ui'

const settings = ref<InstanceType<typeof SettingsModal> | null>(null)
</script>

<template>
  <header class="navbar">
    <button class="hamburger" aria-label="Menu" @click="ui.menuOpen = !ui.menuOpen">
      <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round">
        <path d="M4 6h16M4 12h16M4 18h16" />
      </svg>
    </button>
    <span class="brand">Showtime Notes</span>
    <SyncIndicator />
    <div class="right">
      <ListenerIndicator
        class="listener"
        @click="settings?.openModal('listener')"
        @keydown.enter="settings?.openModal('listener')"
      />
      <NewRecordingModal :hide-button="ui.isSmall" />
      <SettingsModal ref="settings" />
    </div>
  </header>
</template>

<style scoped>
.hamburger {
  display: none;
  background: transparent;
  border: none;
  border-radius: 0;
  padding: 0.2rem 0.4rem;
  line-height: 0;
}
.navbar {
  display: flex;
  align-items: center;
  gap: 1rem;
  padding: 0.4rem 1rem;
  background: #1a1a1a;
  border-bottom: 1px solid #333;
  height: 2.2rem;
}
.brand {
  font-weight: 700;
}
.right {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 1rem;
}
@media (max-width: 1024px) {
  .listener {
    display: none;
  }
}
@media (max-width: 768px) {
  .hamburger {
    display: block;
    align-self: stretch;
    margin: -0.4rem 0 -0.4rem -1rem;
    padding: 0 0.8rem;
  }
  .right {
    align-self: stretch;
    align-items: stretch;
    margin: -0.4rem -1rem -0.4rem auto;
  }
  .brand {
    display: none;
  }
}
</style>
