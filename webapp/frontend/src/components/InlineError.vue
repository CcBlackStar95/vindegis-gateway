<template>
  <div class="inlineError" role="alert">
    <AlertTriangle class="inlineError__icon" :size="18" :stroke-width="1.7" aria-hidden="true" />
    <div class="inlineError__body">
      <strong v-if="title">{{ title }}</strong>
      <p v-if="message">{{ message }}</p>
    </div>
    <AppButton
      v-if="retryLabel"
      class="inlineError__action"
      variant="secondary"
      size="sm"
      @click="$emit('retry')"
    >
      {{ retryLabel }}
    </AppButton>
  </div>
</template>

<script setup>
import { AlertTriangle } from "@lucide/vue";

import AppButton from "@/components/AppButton.vue";

defineProps({
  title: { type: String, default: "" },
  message: { type: String, default: "" },
  retryLabel: { type: String, default: "" },
});

defineEmits(["retry"]);
</script>

<style scoped lang="scss">
.inlineError {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 12px 14px;
  border: 1px solid var(--err);
  border-radius: var(--radius);
  background: var(--danger-soft);
  color: var(--ink);
}

.inlineError__icon {
  flex: none;
  margin-top: 1px;
  color: var(--err);
}

.inlineError__body {
  flex: 1;
  min-width: 0;

  strong {
    display: block;
    color: var(--err);
    font-size: 12.5px;
    font-weight: 600;
  }

  p {
    margin-top: 3px;
    color: var(--ink-2);
    font-size: 12.5px;
    overflow-wrap: anywhere;
  }
}

.inlineError__action {
  flex: none;
}
</style>
