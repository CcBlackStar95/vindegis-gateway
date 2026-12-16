<template>
  <span class="statusDot">
    <span class="statusDot__mark" :class="`statusDot__mark--${tone}`" aria-hidden="true" />
    <span v-if="label" class="statusDot__label">{{ label }}</span>
  </span>
</template>

<script setup>
defineProps({
  tone: { type: String, default: "muted" },
  label: { type: String, default: "" },
});
</script>

<style scoped lang="scss">
.statusDot {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  color: var(--ink-2);
  font-size: 12px;
  white-space: nowrap;
}

.statusDot__mark {
  width: 6px;
  height: 6px;
  flex: none;
  border-radius: 50%;
  background: var(--ink-3);
}

.statusDot__mark--ok {
  background: var(--ok);
}

.statusDot__mark--warn {
  background: var(--warn);
}

.statusDot__mark--err {
  background: var(--err);
}

.statusDot__mark--muted {
  background: var(--ink-3);
}
</style>
