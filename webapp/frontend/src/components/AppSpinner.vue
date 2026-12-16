<template>
  <span class="spinner" :class="`spinner--${size}`" role="status" aria-live="polite">
    <span class="spinner__circle" aria-hidden="true"></span>
    <span v-if="label" class="spinner__label">{{ label }}</span>
  </span>
</template>

<script setup>
defineProps({
  label: { type: String, default: "" },
  size: { type: String, default: "md" },
});
</script>

<style scoped lang="scss">
.spinner {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  color: var(--ink-2);
  font-size: 12.5px;
}

.spinner__circle {
  width: 16px;
  height: 16px;
  border: 2px solid var(--line-strong);
  border-top-color: var(--accent);
  border-radius: 50%;
  animation: spin 0.8s linear infinite;
}

.spinner--sm .spinner__circle {
  width: 12px;
  height: 12px;
  border-width: 1.5px;
}

.spinner--lg .spinner__circle {
  width: 22px;
  height: 22px;
}

.spinner__label {
  white-space: nowrap;
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}
</style>
