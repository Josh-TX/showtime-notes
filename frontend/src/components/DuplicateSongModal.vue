<script setup lang="ts">
import { nextTick, ref } from 'vue'
import { api } from '../api'
import { useShowStore } from '../store/show'

const store = useShowStore()
const dialog = ref<HTMLDialogElement | null>(null)
const input = ref<HTMLInputElement | null>(null)
const name = ref('')
const sourceId = ref<string | null>(null)
const busy = ref(false)

// "Foo" -> "Foo (1)"; "Foo (1)" -> "Foo (2)"
function defaultName(songName: string): string {
  const m = /^(.*) \((\d+)\)$/.exec(songName)
  return m ? `${m[1]} (${Number(m[2]) + 1})` : `${songName} (1)`
}

async function openModal(songId: string, songName: string): Promise<void> {
  sourceId.value = songId
  name.value = defaultName(songName)
  busy.value = false
  dialog.value?.showModal()
  await nextTick() // let v-model write the name into the input before selecting it
  input.value?.focus()
  input.value?.select()
}
function closeModal(): void {
  dialog.value?.close()
}
defineExpose({ openModal })

async function submit(): Promise<void> {
  const trimmed = name.value.trim()
  if (!trimmed || !sourceId.value || busy.value) return
  busy.value = true
  try {
    const song = await api.duplicateSong(sourceId.value, trimmed)
    closeModal()
    await store.selectSong(song.id)
  } catch (err) {
    console.error(err)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <dialog ref="dialog" class="duplicate-modal" @click.self="closeModal">
    <form class="modal-content" @submit.prevent="submit">
      <h2>Duplicate Song</h2>
      <label for="duplicate-name">New song name</label>
      <input id="duplicate-name" ref="input" v-model="name" class="name-input" />
      <div class="modal-footer">
        <button type="button" @click="closeModal">Cancel</button>
        <button type="submit" :disabled="!name.trim() || busy">Duplicate</button>
      </div>
    </form>
  </dialog>
</template>

<style scoped>
.duplicate-modal {
  border: none;
  border-radius: 8px;
  padding: 0;
  background: transparent;
  max-width: 480px;
  width: 90vw;
}
.duplicate-modal::backdrop {
  background: rgba(0, 0, 0, 0.6);
}
.modal-content {
  background: #141416;
  color: inherit;
  padding: 1.25rem;
  border-radius: 8px;
  display: flex;
  flex-direction: column;
  gap: 0.4rem;
}
h2 {
  margin: 0 0 0.4rem;
  font-size: 1.2rem;
}
label {
  font-size: 0.9rem;
  color: #aaa;
}
.name-input {
  font-size: 1.1rem;
  background: #1c1c1c;
  color: inherit;
  border: 1px solid #333;
  padding: 0.3rem 0.5rem;
}
.modal-footer {
  display: flex;
  justify-content: space-between;
  margin-top: 0.6rem;
}
</style>
