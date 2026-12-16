<template>
  <Teleport to="body">
    <div v-if="open" class="tour">
      <div class="tour__blocker" aria-hidden="true"></div>

      <div
        v-if="targetRect"
        class="tour__spotlight"
        :style="spotlightStyle"
        aria-hidden="true"
      ></div>
      <div v-else class="tour__veil" aria-hidden="true"></div>

      <div
        ref="cardRef"
        class="tour__card"
        :class="`tour__card--${cardPosition}`"
        role="dialog"
        aria-modal="true"
        :aria-labelledby="titleId"
        tabindex="-1"
      >
        <p class="tour__progress">
          {{ t("tour.progress", { current: currentIndex + 1, total: steps.length }) }}
        </p>
        <h2 :id="titleId" class="tour__title">{{ title }}</h2>
        <p class="tour__body">{{ body }}</p>
        <p v-if="missing" class="tour__missing">{{ t("tour.missing") }}</p>

        <div class="tour__actions">
          <button
            v-if="currentIndex > 0"
            type="button"
            class="tour__btn"
            @click="back"
          >
            {{ t("tour.back") }}
          </button>
          <button type="button" class="tour__btn tour__btn--ghost" @click="close">
            {{ t("tour.skip") }}
          </button>
          <button
            v-if="!isLast"
            type="button"
            class="tour__btn tour__btn--primary"
            @click="next"
          >
            {{ t("tour.next") }}
          </button>
          <button
            v-else
            type="button"
            class="tour__btn tour__btn--primary"
            @click="close"
          >
            {{ t("tour.done") }}
          </button>
        </div>
      </div>
    </div>
  </Teleport>
</template>

<script setup>
import {
  computed,
  nextTick,
  onBeforeUnmount,
  ref,
  useId,
  watch,
} from "vue";
import { useI18n } from "vue-i18n";
import { useRouter } from "vue-router";

import { useAuthStore } from "@/stores/auth";
import { useServicesStore } from "@/stores/services";

const open = defineModel({ type: Boolean, default: false });

const { t } = useI18n();
const router = useRouter();
const auth = useAuthStore();
const servicesStore = useServicesStore();

const cardRef = ref(null);
const targetEl = ref(null);
const targetRect = ref(null);
const missing = ref(false);
const currentIndex = ref(0);

const titleId = `tour-title-${useId()}`;

const SPOTLIGHT_PADDING = 6;
const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

const hasService = computed(() => servicesStore.services.length > 0);

const firstSlug = computed(() => servicesStore.services[0]?.slug || "");

const detailRoute = computed(() =>
  firstSlug.value ? `/services/${firstSlug.value}` : "/services",
);

const allSteps = computed(() => [
  { key: "welcome" },
  { key: "services", target: '[data-tour="nav-services"]', route: "/services" },
  {
    key: "serviceTable",
    target: '[data-tour="service-table"]',
    route: "/services",
    serviceOnly: true,
  },
  {
    key: "create",
    target: '[data-tour="create-service"]',
    route: "/services",
    adminOnly: true,
  },
  {
    key: "apply",
    target: '[data-tour="apply-routes"]',
    route: "/services",
    adminOnly: true,
  },
  {
    key: "serviceTabs",
    target: '[data-tour="service-tabs"]',
    route: detailRoute.value,
    serviceOnly: true,
  },
  {
    key: "serviceTabRoute",
    target: '[data-tour="service-tab-route"]',
    route: detailRoute.value,
    serviceOnly: true,
    activate: "click",
  },
  {
    key: "serviceTabEnvironment",
    target: '[data-tour="service-tab-environment"]',
    route: detailRoute.value,
    serviceOnly: true,
    activate: "click",
  },
  {
    key: "serviceTabDeploy",
    target: '[data-tour="service-tab-deploy"]',
    route: detailRoute.value,
    serviceOnly: true,
    activate: "click",
  },
  {
    key: "access",
    target: '[data-tour="nav-access"]',
    route: "/access",
    adminOnly: true,
  },
  { key: "audit", target: '[data-tour="nav-audit"]', route: "/audit" },
  {
    key: "client",
    target: '[data-tour="client-compose"]',
    route: "/services",
    serviceOnly: true,
  },
  { key: "done" },
]);

const steps = computed(() =>
  allSteps.value.filter(
    (step) =>
      (!step.adminOnly || auth.isAdmin) && (!step.serviceOnly || hasService.value),
  ),
);

const currentStep = computed(() => steps.value[currentIndex.value] || null);

const isLast = computed(() => currentIndex.value >= steps.value.length - 1);

const title = computed(() =>
  currentStep.value ? t(`tour.steps.${currentStep.value.key}Title`) : "",
);

const body = computed(() =>
  currentStep.value ? t(`tour.steps.${currentStep.value.key}Body`) : "",
);

const cardPosition = computed(() => {
  if (!targetRect.value) return "center";
  const targetCenter = targetRect.value.top + targetRect.value.height / 2;
  return targetCenter < window.innerHeight / 2 ? "bottom" : "top";
});

const spotlightStyle = computed(() => {
  if (!targetRect.value) return {};
  return {
    top: `${targetRect.value.top}px`,
    left: `${targetRect.value.left}px`,
    width: `${targetRect.value.width}px`,
    height: `${targetRect.value.height}px`,
  };
});

let previousFocus = null;
let navToken = 0;

function nextFrame() {
  return new Promise((resolve) => window.requestAnimationFrame(resolve));
}

function focusCard() {
  nextTick(() => cardRef.value?.focus());
}

function rectFor(element) {
  const rect = element.getBoundingClientRect();
  return {
    top: rect.top - SPOTLIGHT_PADDING,
    left: rect.left - SPOTLIGHT_PADDING,
    width: rect.width + SPOTLIGHT_PADDING * 2,
    height: rect.height + SPOTLIGHT_PADDING * 2,
  };
}

function updateRect() {
  const element = targetEl.value;
  if (!element || !element.isConnected) {
    targetEl.value = null;
    targetRect.value = null;
    return;
  }
  const rect = element.getBoundingClientRect();
  if (rect.width === 0 && rect.height === 0) {
    targetEl.value = null;
    targetRect.value = null;
    missing.value = Boolean(currentStep.value?.target);
    return;
  }
  targetRect.value = rectFor(element);
}

async function waitForTarget(selector, token) {
  const deadline = Date.now() + 2500;
  while (Date.now() < deadline) {
    if (!open.value || token !== navToken) return null;
    const element = document.querySelector(selector);
    if (element) return element;
    await new Promise((resolve) => window.setTimeout(resolve, 40));
  }
  return null;
}

async function goToStep(index) {
  const step = steps.value[index];
  if (!step) return;

  const token = ++navToken;
  currentIndex.value = index;
  missing.value = false;
  targetEl.value = null;
  targetRect.value = null;

  if (step.route && router.currentRoute.value.path !== step.route) {
    try {
      await router.push(step.route);
    } catch {
      // Navigation can be aborted by a guard; the step still renders.
    }
  }

  if (!open.value || token !== navToken) return;
  await nextTick();

  if (!step.target) {
    focusCard();
    return;
  }

  const element = await waitForTarget(step.target, token);
  if (!open.value || token !== navToken) return;

  if (!element) {
    missing.value = true;
    focusCard();
    return;
  }

  targetEl.value = element;
  element.scrollIntoView({ block: "center", inline: "center" });

  if (step.activate === "click") {
    element.click();
    await nextFrame();
    await nextFrame();
    const refreshed = document.querySelector(step.target);
    if (refreshed) {
      targetEl.value = refreshed;
      refreshed.scrollIntoView({ block: "center", inline: "center" });
    }
    await nextFrame();
  } else {
    await nextFrame();
    await nextFrame();
  }

  if (!open.value || token !== navToken) return;
  updateRect();
  focusCard();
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

function focusableNodes() {
  const card = cardRef.value;
  if (!card) return [];
  return Array.from(card.querySelectorAll(FOCUSABLE)).filter(
    (node) => node.offsetParent !== null,
  );
}

function trapFocus(event) {
  const card = cardRef.value;
  if (!card) return;
  const nodes = focusableNodes();
  if (!nodes.length) {
    event.preventDefault();
    card.focus();
    return;
  }

  const first = nodes[0];
  const last = nodes[nodes.length - 1];
  const active = document.activeElement;

  if (event.shiftKey) {
    if (active === first || active === card || !card.contains(active)) {
      event.preventDefault();
      last.focus();
    }
  } else if (active === last || active === card || !card.contains(active)) {
    event.preventDefault();
    first.focus();
  }
}

function onKeydown(event) {
  if (!open.value) return;
  if (event.key === "Escape") {
    event.preventDefault();
    close();
    return;
  }
  if (event.key === "Tab") trapFocus(event);
}

function onViewportChange() {
  if (open.value) updateRect();
}

function addListeners() {
  window.addEventListener("resize", onViewportChange);
  window.addEventListener("scroll", onViewportChange, true);
  document.addEventListener("keydown", onKeydown);
}

function removeListeners() {
  window.removeEventListener("resize", onViewportChange);
  window.removeEventListener("scroll", onViewportChange, true);
  document.removeEventListener("keydown", onKeydown);
}

async function start() {
  previousFocus = document.activeElement;
  currentIndex.value = 0;
  addListeners();
  if (!servicesStore.services.length) {
    try {
      await servicesStore.loadServices();
    } catch {
      // Service-specific steps are skipped when the list cannot be loaded.
    }
  }
  if (!open.value) return;
  await goToStep(0);
}

function stop() {
  navToken += 1;
  removeListeners();
  targetEl.value = null;
  targetRect.value = null;
  missing.value = false;
  currentIndex.value = 0;
  if (previousFocus && typeof previousFocus.focus === "function") {
    previousFocus.focus();
  }
  previousFocus = null;
}

watch(open, (isOpen) => {
  if (isOpen) start();
  else stop();
});

onBeforeUnmount(stop);
</script>

<style scoped lang="scss">
.tour__blocker,
.tour__veil {
  position: fixed;
  inset: 0;
  z-index: 1000;
}

.tour__blocker {
  background: transparent;
}

.tour__veil {
  background: rgba(9, 11, 13, 0.62);
}

.tour__spotlight {
  position: fixed;
  z-index: 1001;
  border-radius: 4px;
  box-shadow: 0 0 0 9999px rgba(9, 11, 13, 0.62);
  outline: 2px solid var(--accent);
  outline-offset: 1px;
  pointer-events: none;
  transition:
    top 0.12s ease,
    left 0.12s ease,
    width 0.12s ease,
    height 0.12s ease;
}

.tour__card {
  position: fixed;
  z-index: 1002;
  width: min(390px, calc(100vw - 32px));
  padding: 18px;
  border: 1px solid var(--line-strong);
  border-radius: var(--radius-lg);
  background: var(--surface);
  box-shadow: var(--shadow-pop);
  color: var(--ink);

  &:focus {
    outline: none;
  }

  &:focus-visible {
    outline: 2px solid var(--accent);
    outline-offset: 3px;
  }
}

.tour__card--bottom {
  right: 24px;
  bottom: 24px;
}

.tour__card--top {
  top: 24px;
  right: 24px;
}

.tour__card--center {
  top: 50%;
  left: 50%;
  transform: translate(-50%, -50%);
}

.tour__progress {
  color: var(--ink-3);
  font-family: var(--font-mono);
  font-size: 10.5px;
  letter-spacing: 0.05em;
  text-transform: uppercase;
}

.tour__title {
  margin-top: 6px;
  font-size: 17px;
  font-weight: 600;
  letter-spacing: -0.01em;
}

.tour__body {
  margin-top: 8px;
  color: var(--ink-2);
  font-size: 13px;
  line-height: 1.5;
}

.tour__missing {
  margin-top: 10px;
  padding: 8px 10px;
  border-left: 2px solid var(--warn);
  background: var(--surface-2);
  color: var(--ink-2);
  font-size: 12px;
}

.tour__actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 18px;
  padding-top: 14px;
  border-top: 1px solid var(--line);
}

.tour__btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  height: 32px;
  padding: 0 12px;
  border: 1px solid var(--line-strong);
  border-radius: var(--radius);
  background: var(--surface);
  color: var(--ink);
  font-size: 12.5px;
  font-weight: 500;
  cursor: pointer;
  transition:
    background-color 0.12s ease,
    border-color 0.12s ease,
    color 0.12s ease;

  &:hover {
    border-color: var(--ink-3);
  }

  &:focus-visible {
    outline: 2px solid var(--accent);
    outline-offset: 2px;
  }
}

.tour__btn--ghost {
  margin-right: auto;
  border-color: transparent;
  background: transparent;
  color: var(--ink-2);

  &:hover {
    border-color: transparent;
    background: var(--surface-2);
    color: var(--ink);
  }
}

.tour__btn--primary {
  border-color: var(--accent);
  background: var(--accent);
  color: var(--accent-ink);

  &:hover {
    border-color: var(--accent-hover);
    background: var(--accent-hover);
  }
}

@media (max-width: 640px) {
  .tour__card {
    right: 12px;
    left: 12px;
    width: auto;
    max-width: none;
    transform: none;
  }

  .tour__card--center {
    top: auto;
    bottom: 12px;
  }

  .tour__card--top {
    top: 12px;
  }

  .tour__card--bottom {
    bottom: 12px;
  }

  .tour__btn--ghost {
    margin-right: 0;
  }
}
</style>
