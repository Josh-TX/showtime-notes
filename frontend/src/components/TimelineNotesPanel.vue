<script setup lang="ts">
import { useShowStore } from '../store/show'
import { oneClickApply } from '../store/noteEdit'
import FavoritesColumn from './FavoritesColumn.vue'
import TrashBubble from './TrashBubble.vue'

const store = useShowStore()
</script>

<template>
  <div class="timeline-notes-panel">
    <div class="card" :class="{ applying: oneClickApply }">
      <span v-if="oneClickApply" class="apply-label">One-Click Apply</span>
      <div class="card-body">
        <FavoritesColumn class="favorites-divider" title="Favorites 1" :column="0" :notes="store.show?.favorites[0] ?? []" />
        <FavoritesColumn class="favorites-divider" title="Favorites 2" :column="1" :notes="store.show?.favorites[1] ?? []" />
        <FavoritesColumn title="Favorites 3" :column="2" :notes="store.show?.favorites[2] ?? []" />
      </div>
    </div>
    <TrashBubble />
  </div>
</template>

<style scoped>
.timeline-notes-panel {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 0.4rem;
  margin-bottom: 0.5rem;
}
.card {
  position: relative;
  flex: 1;
  min-height: 0;
  display: flex;
  border: 1px solid #333;
  border-radius: 6px;
  background: #16161a;
}
.card.applying {
  border-color: #2e8bff;
  box-shadow: 0 0 0 1px #2e8bff;
}
.apply-label {
  position: absolute;
  top: 0;
  right: 0;
  z-index: 1;
  padding: 0.1rem 0.5rem;
  border-radius: 0 5px 0 4px;
  font-size: 0.75rem;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  color: #fff;
  background: #2e8bff;
  text-shadow: 0 1px 3px rgba(0, 0, 0, 0.7);
  pointer-events: none;
}
.card-body {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  flex: 1;
  min-height: 12rem;
}
.favorites-divider {
  border-right: 1px solid #333;
}
</style>
