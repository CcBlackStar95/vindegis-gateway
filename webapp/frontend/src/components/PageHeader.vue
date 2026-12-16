<template>
  <header class="pageHeader">
    <div class="pageHeader__text">
      <p class="pageHeader__eyebrow">{{ eyebrow }}</p>
      <h1>{{ title }}</h1>
      <p v-if="description" class="pageHeader__description">{{ description }}</p>
    </div>
    <div v-if="$slots.actions" class="pageHeader__actions">
      <slot name="actions" />
    </div>
  </header>
</template>

<script setup>
defineProps({
  eyebrow: { type: String, required: true },
  title: { type: String, required: true },
  description: { type: String, default: "" },
});
</script>

<style scoped lang="scss">
.pageHeader {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 24px;
  margin-bottom: 22px;
}

.pageHeader__text {
  min-width: 0;
}

.pageHeader__eyebrow {
  color: var(--ink-3);
  font-size: 10.5px;
  font-weight: 500;
  letter-spacing: 0.09em;
  text-transform: uppercase;
}

h1 {
  margin-top: 5px;
  font-size: 22px;
  font-weight: 600;
  letter-spacing: -0.012em;
}

.pageHeader__description {
  max-width: 72ch;
  margin-top: 6px;
  color: var(--ink-2);
  font-size: 13px;
}

.pageHeader__actions {
  display: flex;
  flex: none;
  align-items: center;
  gap: 8px;
}

@media (max-width: 700px) {
  .pageHeader {
    flex-direction: column;
    gap: 14px;
  }
}
</style>
