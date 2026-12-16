<template>
  <Teleport to="body">
    <dialog
      ref="dialogRef"
      class="appDialog"
      :class="`appDialog--${size}`"
      :aria-labelledby="titleId"
      @cancel.prevent="close"
      @close="onNativeClose"
    >
      <div class="appDialog__surface">
        <header class="appDialog__head">
          <h2 :id="titleId" class="appDialog__title">{{ title }}</h2>
          <button
            class="appDialog__close"
            type="button"
            :title="closeLabel"
            :aria-label="closeLabel"
            @click="close"
          >
            <X :size="15" :stroke-width="1.7" aria-hidden="true" />
          </button>
        </header>

        <div class="appDialog__body">
          <slot />
        </div>

        <footer v-if="$slots.footer" class="appDialog__foot">
          <slot name="footer" />
        </footer>
      </div>
    </dialog>
  </Teleport>
</template>

<script setup>
import { X } from "@lucide/vue";
import { onMounted, ref, useId, watch } from "vue";

const open = defineModel({ type: Boolean, default: false });

defineProps({
  title: { type: String, required: true },
  closeLabel: { type: String, required: true },
  size: { type: String, default: "md" },
});

const emit = defineEmits(["close"]);

const dialogRef = ref(null);
const titleId = useId();

function show() {
  const element = dialogRef.value;
  if (!element || element.open) return;
  element.showModal();
}

function hide() {
  const element = dialogRef.value;
  if (element?.open) element.close();
}

function close() {
  open.value = false;
  hide();
  emit("close");
}

function onNativeClose() {
  if (!open.value) return;
  open.value = false;
  emit("close");
}

watch(
  open,
  (value) => {
    if (value) show();
    else hide();
  },
  { flush: "post" },
);

onMounted(() => {
  if (open.value) show();
});
</script>

<style scoped lang="scss">
.appDialog {
  width: min(720px, calc(100vw - 32px));
  max-height: min(calc(100%), calc(100vh - 48px));
  padding: 0;
  overflow: hidden;
  border: 1px solid var(--line-strong);
  border-radius: var(--radius-lg);
  background: var(--surface);
  box-shadow: var(--shadow-pop);
  color: var(--ink);

  &::backdrop {
    background: rgba(16, 18, 20, 0.48);
  }
}

.appDialog--wide {
  width: min(1060px, calc(100vw - 32px));
}

.appDialog__surface {
  display: flex;
  flex-direction: column;
  max-height: calc(100vh - 48px);
  max-height: calc(100dvh - 48px);
  overflow: hidden;
}

.appDialog__head {
  display: flex;
  flex: none;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  padding: 14px 16px;
  border-bottom: 1px solid var(--line);
}

.appDialog__title {
  font-size: 14px;
  font-weight: 600;
}

.appDialog__close {
  display: grid;
  place-items: center;
  flex: none;
  width: 26px;
  height: 26px;
  padding: 0;
  border: 1px solid transparent;
  border-radius: var(--radius);
  background: transparent;
  color: var(--ink-3);
  cursor: pointer;

  &:hover {
    border-color: var(--line);
    background: var(--surface-2);
    color: var(--ink);
  }
}

.appDialog__body {
  flex: 1 1 auto;
  min-height: 0;
  padding: 16px;
  overflow: auto;
  overflow: overlay;
  overscroll-behavior: contain;
}

.appDialog__foot {
  display: flex;
  flex: none;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
  padding: 12px 16px;
  border-top: 1px solid var(--line);
  background: var(--surface);
}
</style>
