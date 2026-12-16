<template>
  <div class="appTabs" role="tablist">
    <button
      v-for="tab in items"
      :key="tab.key"
      class="appTabs__tab"
      :class="{ 'is-active': tab.key === model }"
      type="button"
      role="tab"
      :aria-selected="tab.key === model"
      :data-tour="tab.tour"
      @click="model = tab.key"
    >
      {{ tab.label }}
    </button>
  </div>
</template>

<script setup>
const model = defineModel({ type: String, required: true });

defineProps({
  items: { type: Array, required: true },
});
</script>

<style scoped lang="scss">
.appTabs {
  display: flex;
  gap: 22px;
  border-bottom: 1px solid var(--line);
}

.appTabs__tab {
  position: relative;
  padding: 0 1px 10px;
  border: 0;
  background: transparent;
  color: var(--ink-2);
  font-size: 12.5px;
  cursor: pointer;

  &:hover {
    color: var(--ink);
  }

  &.is-active {
    color: var(--ink);
    font-weight: 500;
  }

  &.is-active::after {
    position: absolute;
    right: 0;
    bottom: -1px;
    left: 0;
    height: 2px;
    background: var(--accent);
    content: "";
  }
}
</style>
