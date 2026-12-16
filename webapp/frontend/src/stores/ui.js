import { ref } from "vue";
import { defineStore } from "pinia";

let sequence = 0;

export const useUiStore = defineStore("ui", () => {
  const toasts = ref([]);

  function dismiss(id) {
    toasts.value = toasts.value.filter((toast) => toast.id !== id);
  }

  function notify(message, tone = "info", timeout = 6000) {
    const id = ++sequence;
    toasts.value = [...toasts.value, { id, message, tone }];
    if (timeout > 0 && typeof window !== "undefined") {
      window.setTimeout(() => dismiss(id), timeout);
    }
    return id;
  }

  return { toasts, notify, dismiss };
});
