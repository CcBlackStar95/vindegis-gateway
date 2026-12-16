<template>
  <section class="panel">
    <header v-if="title || $slots.actions" class="panel__head">
      <h2>{{ title }}</h2>
      <div v-if="$slots.actions" class="panel__actions">
        <slot name="actions" />
      </div>
    </header>
    <div class="panel__body" :class="{ 'panel__body--flush': flush }">
      <slot />
    </div>
  </section>
</template>

<script setup>
defineProps({
  title: { type: String, default: "" },
  flush: { type: Boolean, default: false },
});
</script>

<style scoped lang="scss">
.panel {
  border: 1px solid var(--line);
  border-radius: var(--radius);
  background: var(--surface);

  &__head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 16px;
    padding: 11px 14px;
    border-bottom: 1px solid var(--line);

    h2 {
      font-size: 12.5px;
      font-weight: 600;
      letter-spacing: 0.005em;
    }
  }

  &__actions {
    display: flex;
    align-items: center;
    gap: 8px;
  }

  &__body {
    padding: 16px;

    &--flush {
      padding: 0;
    }
  }
}
</style>
