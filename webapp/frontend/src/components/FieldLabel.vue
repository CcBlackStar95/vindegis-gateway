<template>
  <div class="fieldLabel">
    <label class="field__label" :for="htmlFor">{{ text }}</label>
    <FieldHelp :field="field" :help="help" />
  </div>
</template>

<script setup>
import FieldHelp from "@/components/FieldHelp.vue";

defineProps({
  htmlFor: { type: String, required: true },
  text: { type: String, required: true },
  field: { type: String, required: true },
  help: { type: String, default: "" },
});
</script>

<style scoped lang="scss">
.fieldLabel {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px;
  min-width: 0;
}

.field__label {
  color: var(--ink-2);
  font-size: 11.5px;
  font-weight: 500;
}
</style>
