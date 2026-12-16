import { computed, ref } from "vue";
import { defineStore } from "pinia";

const STORAGE_KEY = "vindegis-theme";

function initialTheme() {
  return document.documentElement.dataset.theme === "dark" ? "dark" : "light";
}

export const useThemeStore = defineStore("theme", () => {
  const mode = ref(initialTheme());
  const isDark = computed(() => mode.value === "dark");

  function apply(next, persist = true) {
    mode.value = next;
    document.documentElement.dataset.theme = next;
    document.documentElement.style.colorScheme = next;
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute("content", next === "dark" ? "#0B111A" : "#0F1A33");
    if (persist) {
      try {
        localStorage.setItem(STORAGE_KEY, next);
      } catch {
        // Storage can be unavailable (private mode); the theme still applies for this page.
      }
    }
  }

  function toggle() {
    apply(isDark.value ? "light" : "dark");
  }

  return { mode, isDark, toggle };
});
