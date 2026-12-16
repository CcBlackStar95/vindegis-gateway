<template>
  <div ref="root" class="presetSelect">
    <button
      type="button"
      class="presetSelect__trigger"
      :disabled="loading || presets.length === 0"
      :aria-expanded="open"
      aria-haspopup="listbox"
      @click="toggle"
      @keydown.down.prevent="openMenu"
      @keydown.esc="open = false"
    >
      <span class="presetSelect__label">
        <strong>{{ selected ? selected.name : loading ? t("service.form.presets.loading") : t("service.form.presets.choose") }}</strong>
        <small v-if="selected">{{ selected.description }}</small>
      </span>
      <ChevronDown class="presetSelect__chevron" :size="18" aria-hidden="true" />
    </button>

    <ul v-if="open" class="presetSelect__menu" role="listbox">
      <li v-for="preset in presets" :key="preset.id">
        <button
          type="button"
          class="presetSelect__option"
          role="option"
          :aria-selected="preset.id === modelValue"
          @click="choose(preset)"
        >
          <span class="presetSelect__optionText">
            <strong>{{ preset.name }}</strong>
            <small>{{ preset.description }}</small>
            <code v-if="managed" class="presetSelect__image">{{ preset.image }}</code>
          </span>
          <Check v-if="preset.id === modelValue" :size="18" aria-hidden="true" />
        </button>
      </li>
    </ul>

    <p v-if="error" class="presetSelect__error" role="alert">{{ error }}</p>
  </div>
</template>

<script setup>
import { Check, ChevronDown } from "@lucide/vue";
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import { useI18n } from "vue-i18n";

const props = defineProps({
  presets: { type: Array, default: () => [] },
  modelValue: { type: String, default: "" },
  managed: { type: Boolean, default: true },
  loading: { type: Boolean, default: false },
  error: { type: String, default: "" },
});
const emit = defineEmits(["update:modelValue"]);
const { t } = useI18n();

const root = ref(null);
const open = ref(false);
const selected = computed(
  () => props.presets.find((item) => item.id === props.modelValue) || null,
);

function toggle() {
  open.value = !open.value;
}

function openMenu() {
  if (!props.loading && props.presets.length) open.value = true;
}

function choose(preset) {
  emit("update:modelValue", preset.id);
  open.value = false;
}

function onDocumentClick(event) {
  if (root.value && !root.value.contains(event.target)) open.value = false;
}

onMounted(() => document.addEventListener("click", onDocumentClick));
onBeforeUnmount(() => document.removeEventListener("click", onDocumentClick));
</script>

<style scoped>
.presetSelect {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.presetSelect__trigger {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  min-height: 48px;
  padding: 8px 10px;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: var(--surface);
  color: inherit;
  text-align: left;
  cursor: pointer;
}

.presetSelect__trigger:disabled {
  cursor: not-allowed;
  opacity: 0.65;
}

.presetSelect__label {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
}

.presetSelect__label strong {
  font-weight: 600;
}

.presetSelect__label small,
.presetSelect__optionText small {
  color: var(--text-muted, inherit);
  font-size: 0.82em;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.presetSelect__chevron {
  flex: 0 0 auto;
}

.presetSelect__menu {
  position: absolute;
  z-index: 30;
  top: calc(100% + 4px);
  left: 0;
  right: 0;
  margin: 0;
  padding: 4px;
  list-style: none;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: var(--surface);
  box-shadow: 0 12px 30px rgba(0, 0, 0, 0.18);
}

.presetSelect__option {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  padding: 8px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: inherit;
  text-align: left;
  cursor: pointer;
}

.presetSelect__option:hover,
.presetSelect__option[aria-selected="true"] {
  background: var(--surface-2, rgba(127, 127, 127, 0.12));
}

.presetSelect__optionText {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 1px;
}

.presetSelect__image {
  font-size: 0.76em;
  color: var(--text-muted, inherit);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.presetSelect__error {
  margin: 0;
  color: var(--danger, #b91c1c);
  font-size: 0.85em;
}
</style>
