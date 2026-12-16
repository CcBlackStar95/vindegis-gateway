<template>
  <button
    ref="buttonRef"
    class="fieldHelp"
    type="button"
    :aria-label="t('service.form.helpExplain', { field })"
    :aria-expanded="expanded"
    :aria-controls="panelId"
    @click="toggle"
  >
    <Info :size="11" :stroke-width="2.2" aria-hidden="true" />
  </button>
  <span
    v-show="expanded"
    :id="panelId"
    ref="panelRef"
    class="fieldHelp__panel"
    role="note"
  >
    {{ help }}
  </span>
</template>

<script setup>
import { Info } from "@lucide/vue";
import { onBeforeUnmount, ref, useId, watch } from "vue";
import { useI18n } from "vue-i18n";

defineProps({
  field: { type: String, required: true },
  help: { type: String, default: "" },
});

const { t } = useI18n();
const panelId = `field-help-${useId()}`;
const expanded = ref(false);
const buttonRef = ref(null);
const panelRef = ref(null);

function toggle() {
  expanded.value = !expanded.value;
}

function close() {
  expanded.value = false;
}

function onKeydown(event) {
  if (event.key !== "Escape") return;
  event.preventDefault();
  event.stopPropagation();
  close();
}

function onPointerDown(event) {
  const target = event.target;
  if (buttonRef.value?.contains(target) || panelRef.value?.contains(target)) return;
  close();
}

function addListeners() {
  document.addEventListener("keydown", onKeydown);
  document.addEventListener("pointerdown", onPointerDown);
}

function removeListeners() {
  document.removeEventListener("keydown", onKeydown);
  document.removeEventListener("pointerdown", onPointerDown);
}

watch(expanded, (value) => {
  if (value) addListeners();
  else removeListeners();
});

onBeforeUnmount(removeListeners);
</script>

<style scoped lang="scss">
.fieldHelp {
  display: inline-flex;
  flex: none;
  align-items: center;
  justify-content: center;
  width: 16px;
  height: 16px;
  padding: 0;
  border: 1px solid var(--line-strong);
  border-radius: 50%;
  background: var(--surface);
  color: var(--ink-3);
  cursor: pointer;
  transition:
    border-color 0.12s ease,
    background-color 0.12s ease,
    color 0.12s ease;

  &:hover {
    border-color: var(--accent);
    background: var(--accent-soft);
    color: var(--accent);
  }

  &:focus-visible {
    border-color: var(--accent);
    outline: 2px solid var(--accent);
    outline-offset: 1px;
    color: var(--accent);
  }

  &[aria-expanded="true"] {
    border-color: var(--accent);
    background: var(--accent-soft);
    color: var(--accent);
  }
}

.fieldHelp__panel {
  display: block;
  flex: 0 0 100%;
  width: 100%;
  min-width: 0;
  margin-top: 1px;
  padding: 5px 7px;
  border: 1px solid var(--line);
  border-radius: var(--radius);
  background: var(--surface-2);
  color: var(--ink-2);
  font-size: 11px;
  font-weight: 400;
  line-height: 1.45;
  overflow-wrap: anywhere;
}
</style>
