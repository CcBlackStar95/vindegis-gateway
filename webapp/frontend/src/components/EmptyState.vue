<template>
  <div class="emptyState">
    <p class="emptyState__title">{{ title }}</p>
    <p v-if="description" class="emptyState__description">{{ description }}</p>
    <div v-if="$slots.default" class="emptyState__action">
      <slot />
    </div>
  </div>
</template>

<script setup>
defineProps({
  title: { type: String, required: true },
  description: { type: String, default: "" },
});
</script>

<style scoped lang="scss">
.emptyState {
  padding: 34px 24px;
  text-align: center;
}

.emptyState__title {
  font-size: 13px;
  font-weight: 500;
}

.emptyState__description {
  max-width: 52ch;
  margin: 6px auto 0;
  color: var(--ink-2);
  font-size: 12.5px;
}

.emptyState__action {
  margin-top: 14px;
}
</style>
