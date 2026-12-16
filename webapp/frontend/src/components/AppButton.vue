<template>
  <button
    class="appButton"
    :class="[`appButton--${variant}`, `appButton--${size}`]"
    :type="type"
    :disabled="disabled"
  >
    <slot />
  </button>
</template>

<script setup>
defineProps({
  variant: { type: String, default: "secondary" },
  size: { type: String, default: "md" },
  type: { type: String, default: "button" },
  disabled: { type: Boolean, default: false },
});
</script>

<style scoped lang="scss">
.appButton {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  height: 32px;
  padding: 0 12px;
  border: 1px solid transparent;
  border-radius: var(--radius);
  font-size: 12.5px;
  font-weight: 500;
  cursor: pointer;
  transition:
    background-color 0.12s ease,
    border-color 0.12s ease,
    color 0.12s ease;
}

.appButton--sm {
  height: 28px;
  padding: 0 10px;
  font-size: 12px;
}

.appButton--primary {
  background: var(--accent);
  color: var(--accent-ink);

  &:hover:not(:disabled) {
    background: var(--accent-hover);
  }
}

.appButton--secondary {
  border-color: var(--line-strong);
  background: var(--surface);
  color: var(--ink);

  &:hover:not(:disabled) {
    border-color: var(--ink-3);
  }
}

.appButton--ghost {
  background: transparent;
  color: var(--ink-2);

  &:hover:not(:disabled) {
    background: var(--surface-2);
    color: var(--ink);
  }
}

.appButton--danger {
  border-color: var(--err);
  background: transparent;
  color: var(--err);

  &:hover:not(:disabled) {
    background: var(--danger-soft);
  }
}

.appButton:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}
</style>
