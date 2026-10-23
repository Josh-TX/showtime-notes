<script setup lang="ts">
import { onMounted, ref } from 'vue'
import ListenerSection from './ListenerSection.vue'
import {
  clientSettings,
  SETTING_LIMITS,
  setPlaybackScrollLeftOffsetPercent,
  setTrackingScrollLeftOffsetPercent,
  setAutoSelectNextSeconds,
  setDeviceName,
  setTimelineWidthSeconds,
} from '../store/clientSettings'

type Section = 'client' | 'listener' | 'server'

const dialog = ref<HTMLDialogElement | null>(null)
const section = ref<Section>('client')
const isOpen = ref(false)

function openModal(target?: Section): void {
  if (target) section.value = target
  dialog.value?.showModal()
  isOpen.value = true
}
function closeModal(): void {
  dialog.value?.close()
}

defineExpose({ openModal })

onMounted(() => {
  if (clientSettings.autoBecomeListener) openModal('listener')
})

function onDeviceName(e: Event): void {
  const input = e.target as HTMLInputElement
  setDeviceName(input.value)
  input.value = clientSettings.deviceName
}
function onTimelineWidth(e: Event): void {
  const input = e.target as HTMLInputElement
  setTimelineWidthSeconds(input.value)
  input.value = String(clientSettings.timelineWidthSeconds)
}
function onTrackingOffset(e: Event): void {
  const input = e.target as HTMLInputElement
  setTrackingScrollLeftOffsetPercent(input.value)
  input.value = String(clientSettings.trackingScrollLeftOffsetPercent)
}
function onPlaybackOffset(e: Event): void {
  const input = e.target as HTMLInputElement
  setPlaybackScrollLeftOffsetPercent(input.value)
  input.value = String(clientSettings.playbackScrollLeftOffsetPercent)
}
function onAutoSelectNext(e: Event): void {
  const input = e.target as HTMLInputElement
  setAutoSelectNextSeconds(input.value)
  input.value = String(clientSettings.autoSelectNextSeconds)
}
</script>

<template>
  <div class="settings-root">
    <button class="settings-btn" aria-label="Settings" @click="openModal()">
      <span class="settings-text">Settings</span>
      <svg class="settings-icon" viewBox="0 0 24 24" width="16" height="16" fill="currentColor">
        <path d="M19.14 12.94a7.07 7.07 0 0 0 .06-.94 7.07 7.07 0 0 0-.06-.94l2.03-1.58a.5.5 0 0 0 .12-.64l-1.92-3.32a.5.5 0 0 0-.6-.22l-2.39.96a7.3 7.3 0 0 0-1.62-.94l-.36-2.54a.5.5 0 0 0-.5-.42h-3.84a.5.5 0 0 0-.5.42l-.36 2.54a7.3 7.3 0 0 0-1.62.94l-2.39-.96a.5.5 0 0 0-.6.22L2.7 8.84a.5.5 0 0 0 .12.64l2.03 1.58a7.07 7.07 0 0 0-.06.94 7.07 7.07 0 0 0 .06.94l-2.03 1.58a.5.5 0 0 0-.12.64l1.92 3.32a.5.5 0 0 0 .6.22l2.39-.96c.5.39 1.04.71 1.62.94l.36 2.54a.5.5 0 0 0 .5.42h3.84a.5.5 0 0 0 .5-.42l.36-2.54c.58-.23 1.12-.55 1.62-.94l2.39.96a.5.5 0 0 0 .6-.22l1.92-3.32a.5.5 0 0 0-.12-.64l-2.03-1.58ZM12 15.5a3.5 3.5 0 1 1 0-7 3.5 3.5 0 0 1 0 7Z" />
      </svg>
    </button>

    <dialog ref="dialog" class="settings-modal" @click.self="closeModal" @close="isOpen = false">
      <div class="modal-content">
        <div class="body">
          <nav class="sidebar">
            <button :class="{ active: section === 'client' }" @click="section = 'client'">Client Settings</button>
            <button :class="{ active: section === 'listener' }" @click="section = 'listener'">Listener</button>
            <button :class="{ active: section === 'server' }" @click="section = 'server'">Server Settings</button>
          </nav>
          <div class="section">
            <template v-if="section === 'client'">
              <h2>Client Settings</h2>
              <label>
                Device name
                <input type="text" :value="clientSettings.deviceName" @change="onDeviceName" />
              </label>
              <label>
                Timeline width (seconds)
                <input
                  type="number"
                  :min="SETTING_LIMITS.timelineWidthSeconds.min"
                  :max="SETTING_LIMITS.timelineWidthSeconds.max"
                  step="0.01"
                  :value="clientSettings.timelineWidthSeconds"
                  @change="onTimelineWidth"
                />
              </label>
              <label>
                Tracking auto-scroll left offset (%)
                <input
                  type="number"
                  :min="SETTING_LIMITS.scrollLeftOffsetPercent.min"
                  :max="SETTING_LIMITS.scrollLeftOffsetPercent.max"
                  :value="clientSettings.trackingScrollLeftOffsetPercent"
                  @change="onTrackingOffset"
                />
              </label>
              <label>
                Playback auto-scroll left offset (%)
                <input
                  type="number"
                  :min="SETTING_LIMITS.scrollLeftOffsetPercent.min"
                  :max="SETTING_LIMITS.scrollLeftOffsetPercent.max"
                  :value="clientSettings.playbackScrollLeftOffsetPercent"
                  @change="onPlaybackOffset"
                />
              </label>
              <label>
                Auto-select next song (seconds before end)
                <input
                  type="number"
                  :min="SETTING_LIMITS.autoSelectNextSeconds.min"
                  :max="SETTING_LIMITS.autoSelectNextSeconds.max"
                  step="0.1"
                  :value="clientSettings.autoSelectNextSeconds"
                  @change="onAutoSelectNext"
                />
              </label>
            </template>
            <ListenerSection v-else-if="section === 'listener' && isOpen" />
            <template v-else-if="section === 'server'">
              <h2>Server Settings</h2>
              <p class="empty">no settings implemented yet</p>
            </template>
          </div>
        </div>
        <div class="modal-footer">
          <button @click="closeModal">Close</button>
        </div>
      </div>
    </dialog>
  </div>
</template>

<style scoped>
.settings-icon {
  display: none;
}
@media (max-width: 768px) {
  .settings-text {
    display: none;
  }
  .settings-icon {
    display: block;
  }
  .settings-root {
    display: flex;
  }
  .settings-btn {
    background: transparent;
    border: none;
    border-radius: 0;
    padding: 0 0.8rem;
    line-height: 0;
  }
}
.settings-modal {
  border: none;
  border-radius: 8px;
  padding: 0;
  background: transparent;
  max-width: 640px;
  width: 90vw;
}
.settings-modal::backdrop {
  background: rgba(0, 0, 0, 0.6);
}
.modal-content {
  background: #1e1e1e;
  color: inherit;
  padding: 1.25rem;
  border-radius: 8px;
  display: flex;
  flex-direction: column;
  gap: 0.8rem;
  height: 500px;
  max-height: 90vh;
  box-sizing: border-box;
}
.body {
  display: flex;
  gap: 1rem;
  flex: 1;
  min-height: 0;
}
.sidebar {
  display: flex;
  flex-direction: column;
  gap: 0.3rem;
  width: 160px;
  border-right: 1px solid #333;
  padding-right: 1rem;
}
.sidebar button {
  text-align: left;
  background: none;
  border: none;
  color: #ccc;
  padding: 0.4rem 0.6rem;
  cursor: pointer;
  border-radius: 4px;
}
.sidebar button:hover {
  background: #262626;
}
.sidebar button.active {
  background: #333;
  color: #fff;
}
.section {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 0.8rem;
}
.section h2 {
  margin: 0;
}
.section label {
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
  font-size: 0.85rem;
  color: #ccc;
}
.empty {
  color: #888;
  margin: 0;
}
.modal-footer {
  display: flex;
  justify-content: flex-end;
}
</style>
