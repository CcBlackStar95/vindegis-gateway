<template>
  <section
    v-if="open"
    ref="cardRef"
    class="guide"
    role="region"
    :aria-labelledby="titleId"
    tabindex="-1"
  >
    <header class="guide__head">
      <div class="guide__headText">
        <p class="guide__progress">
          {{ t("service.form.guide.progress", { current: currentIndex + 1, total: steps.length }) }}
        </p>
        <h3 :id="titleId" class="guide__title">{{ title }}</h3>
      </div>
      <button
        type="button"
        class="guide__close"
        :aria-label="t('common.close')"
        :title="t('common.close')"
        @click="close"
      >
        <X :size="14" :stroke-width="1.8" aria-hidden="true" />
      </button>
    </header>

    <p class="guide__body">{{ body }}</p>

    <div class="guide__actions">
      <button
        type="button"
        class="guide__btn guide__btn--ghost"
        :disabled="currentIndex === 0"
        @click="back"
      >
        {{ t("service.form.guide.back") }}
      </button>
      <button type="button" class="guide__btn guide__btn--ghost" @click="close">
        {{ t("service.form.guide.skip") }}
      </button>
      <button
        v-if="!isLast"
        type="button"
        class="guide__btn guide__btn--primary"
        @click="next"
      >
        {{ t("service.form.guide.next") }}
      </button>
      <button
        v-else
        type="button"
        class="guide__btn guide__btn--primary"
        @click="close"
      >
        {{ t("service.form.guide.finish") }}
      </button>
    </div>
  </section>
</template>

<script setup>
import { X } from "@lucide/vue";
import {
  computed,
  nextTick,
  onBeforeUnmount,
  ref,
  useId,
  watch,
} from "vue";
import { useI18n } from "vue-i18n";

const open = defineModel("open", { type: Boolean, default: false });

const props = defineProps({
  kind: {
    type: String,
    default: "http",
    validator: (value) => ["http", "ws", "s3"].includes(value),
  },
});

const { t } = useI18n();

const cardRef = ref(null);
const currentIndex = ref(0);
const highlighted = ref(null);
const titleId = `service-form-guide-${useId()}`;

const HIGHLIGHT_CLASS = "serviceFormGuideTarget";

const destinationTarget = computed(() => {
  if (props.kind === "ws") return '[data-form-tour="ws-upstream"]';
  if (props.kind === "s3") return '[data-form-tour="s3-endpoint"]';
  return '[data-form-tour="upstream"]';
});

const steps = computed(() => [
  { key: "basics", target: '[data-form-tour="slug"]' },
  { key: "container", target: '[data-form-tour="image"]' },
  { key: "route", target: '[data-form-tour="prefix"]' },
  { key: "destination", target: destinationTarget.value },
  { key: "access", target: '[data-form-tour="roles"]' },
  { key: "save", target: '[data-form-tour="save"]' },
  { key: "finish", target: null },
]);

const currentStep = computed(() => steps.value[currentIndex.value] || null);

const isLast = computed(() => currentIndex.value >= steps.value.length - 1);

const title = computed(() =>
  currentStep.value
    ? t(`service.form.guide.steps.${currentStep.value.key}Title`)
    : "",
);

const body = computed(() =>
  currentStep.value
    ? t(`service.form.guide.steps.${currentStep.value.key}Body`)
    : "",
);

let stepToken = 0;

function clearHighlight() {
  const element = highlighted.value;
  if (element) element.classList.remove(HIGHLIGHT_CLASS);
  highlighted.value = null;
}

function focusElement(element) {
  const field = element.matches("input, textarea, select")
    ? element
    : element.querySelector("input, textarea, select");
  if (!field || typeof field.focus !== "function") return;
  field.focus({ preventScroll: true });
}

async function applyStep() {
  const token = ++stepToken;
  clearHighlight();
  await nextTick();
  if (!open.value || token !== stepToken) return;

  const step = currentStep.value;
  if (!step?.target) {
    cardRef.value?.focus({ preventScroll: true });
    return;
  }

  const element = document.querySelector(step.target);
  if (!element || !open.value || token !== stepToken) return;

  highlighted.value = element;
  element.classList.add(HIGHLIGHT_CLASS);
  element.scrollIntoView({ block: "center", inline: "nearest" });
  focusElement(element);
}

function goToStep(index) {
  if (index < 0 || index >= steps.value.length) return;
  currentIndex.value = index;
  applyStep();
}

function next() {
  if (isLast.value) {
    close();
    return;
  }
  goToStep(currentIndex.value + 1);
}

function back() {
  if (currentIndex.value === 0) return;
  goToStep(currentIndex.value - 1);
}

function close() {
  open.value = false;
}

function onKeydown(event) {
  if (!open.value || event.key !== "Escape") return;
  event.preventDefault();
  event.stopPropagation();
  close();
}

function onCancel(event) {
  if (!(event.target instanceof HTMLDialogElement)) return;
  event.preventDefault();
  event.stopPropagation();
}

function addListeners() {
  document.addEventListener("keydown", onKeydown, true);
  document.addEventListener("cancel", onCancel, true);
}

function removeListeners() {
  document.removeEventListener("keydown", onKeydown, true);
  document.removeEventListener("cancel", onCancel, true);
}

watch(
  open,
  async (isOpen) => {
    if (isOpen) {
      currentIndex.value = 0;
      addListeners();
      await nextTick();
      if (open.value) await applyStep();
    } else {
      removeListeners();
      clearHighlight();
      currentIndex.value = 0;
    }
  },
  { immediate: true },
);

watch(
  () => props.kind,
  async () => {
    currentIndex.value = Math.min(currentIndex.value, steps.value.length - 1);
    if (open.value && currentStep.value?.key === "destination") await applyStep();
  },
);

onBeforeUnmount(() => {
  removeListeners();
  clearHighlight();
});
</script>

<style scoped lang="scss">
.guide {
  position: sticky;
  top: 0;
  z-index: 2;
  margin-bottom: 16px;
  padding: 12px 14px;
  border: 1px solid var(--accent-rail);
  border-radius: var(--radius-lg);
  background: var(--surface-2);
  box-shadow: var(--shadow-pop);
  color: var(--ink);

  &:focus {
    outline: none;
  }

  &:focus-visible {
    outline: 2px solid var(--accent);
    outline-offset: 2px;
  }
}

.guide__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

.guide__headText {
  min-width: 0;
}

.guide__progress {
  margin: 0;
  color: var(--ink-3);
  font-family: var(--font-mono);
  font-size: 10.5px;
  letter-spacing: 0.05em;
  text-transform: uppercase;
}

.guide__close {
  display: grid;
  flex: none;
  place-items: center;
  width: 24px;
  height: 24px;
  padding: 0;
  border: 1px solid transparent;
  border-radius: var(--radius);
  background: transparent;
  color: var(--ink-3);
  cursor: pointer;

  &:hover {
    border-color: var(--line);
    background: var(--surface);
    color: var(--ink);
  }

  &:focus-visible {
    outline: 2px solid var(--accent);
    outline-offset: 1px;
  }
}

.guide__title {
  margin-top: 4px;
  font-size: 14px;
  font-weight: 600;
  letter-spacing: -0.01em;
}

.guide__body {
  margin-top: 6px;
  color: var(--ink-2);
  font-size: 12.5px;
  line-height: 1.5;
}

.guide__actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 12px;
  padding-top: 10px;
  border-top: 1px solid var(--line);
}

.guide__btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  height: 30px;
  padding: 0 11px;
  border: 1px solid var(--line-strong);
  border-radius: var(--radius);
  background: var(--surface);
  color: var(--ink);
  font-size: 12px;
  font-weight: 500;
  cursor: pointer;
  transition:
    background-color 0.12s ease,
    border-color 0.12s ease,
    color 0.12s ease;

  &:hover:not(:disabled) {
    border-color: var(--ink-3);
  }

  &:focus-visible {
    outline: 2px solid var(--accent);
    outline-offset: 2px;
  }

  &:disabled {
    opacity: 0.55;
    cursor: not-allowed;
  }
}

.guide__btn--ghost {
  border-color: transparent;
  background: transparent;
  color: var(--ink-2);

  &:hover:not(:disabled) {
    border-color: transparent;
    background: var(--surface);
    color: var(--ink);
  }
}

.guide__btn--primary {
  border-color: var(--accent);
  background: var(--accent);
  color: var(--accent-ink);

  &:hover:not(:disabled) {
    border-color: var(--accent-hover);
    background: var(--accent-hover);
  }
}

:global(.serviceFormGuideTarget) {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
  border-radius: var(--radius);
}

@media (max-width: 640px) {
  .guide__actions {
    justify-content: flex-start;
  }
}
</style>
