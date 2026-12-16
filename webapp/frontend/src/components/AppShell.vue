<template>
  <div class="shell">
    <aside class="rail">
      <RouterLink to="/" class="brand" aria-label="Vindegis Console">
        <img
          class="brand__logo"
          :src="logoUrl"
          alt=""
          width="40"
          height="40"
          aria-hidden="true"
        />
        <span class="brand__text">
          <strong>Vindegis</strong>
          <small>Console</small>
        </span>
      </RouterLink>

      <nav class="nav" aria-label="Primary">
        <RouterLink
          v-for="item in items"
          :key="item.to"
          :to="item.to"
          class="nav__item"
          :class="{ 'is-active': isActive(item) }"
          :title="item.label"
          :aria-label="item.label"
          :aria-current="isActive(item) ? 'page' : undefined"
          :data-tour="item.tour"
        >
          <component :is="item.icon" :size="16" :stroke-width="1.6" aria-hidden="true" />
          <span class="nav__label">{{ item.label }}</span>
        </RouterLink>
      </nav>

      <div class="rail__foot">
        <span class="avatar mono">{{ auth.initials || t("auth.initialsFallback") }}</span>
        <span class="rail__user">
          <strong>{{ auth.displayName || t("auth.unknownUser") }}</strong>
          <small>{{ roleLabel }}</small>
        </span>
        <button
          v-if="auth.authenticated"
          class="rail__signout"
          type="button"
          :title="t('auth.signOut')"
          :aria-label="t('auth.signOut')"
          @click="signOut"
        >
          <LogOut :size="15" :stroke-width="1.6" aria-hidden="true" />
          <span class="rail__signoutLabel">{{ t("auth.signOut") }}</span>
        </button>
      </div>
    </aside>

    <div class="main">
      <header class="topbar">
        <span class="topbar__env mono">{{ APP_ENV }}</span>
        <div class="topbar__right">
          <RouterLink
            v-if="servicesStore.routesDirty"
            to="/services"
            class="topbar__pending"
            :title="t('services.gateway.pendingShort')"
          >
            <AlertTriangle :size="13" :stroke-width="1.8" aria-hidden="true" />
            <span>{{ t("services.gateway.pendingShort") }}</span>
          </RouterLink>
          <StatusDot
            :tone="gatewayHealthTone(servicesStore.gatewayHealth)"
            :label="t(gatewayHealthKey(servicesStore.gatewayHealth))"
          />
          <span class="topbar__count mono">
            {{ t("topbar.routes", { count: routeCount }) }}
          </span>
          <span class="topbar__version mono">{{ t("app.version") }}</span>
          <button
            v-if="auth.authenticated"
            class="topbar__help"
            type="button"
            data-tour="tour-button"
            :title="t('tour.start')"
            :aria-label="t('tour.start')"
            @click="tourOpen = true"
          >
            <CircleHelp :size="15" :stroke-width="1.6" aria-hidden="true" />
          </button>
          <button
            class="themeToggle"
            type="button"
            :title="themeLabel"
            :aria-label="themeLabel"
            @click="theme.toggle()"
          >
            <Sun v-if="theme.isDark" :size="15" :stroke-width="1.6" aria-hidden="true" />
            <Moon v-else :size="15" :stroke-width="1.6" aria-hidden="true" />
          </button>
        </div>
      </header>

      <main class="content">
        <div v-if="auth.loading || !auth.initialized" class="shellState">
          <AppSpinner :label="t('auth.initializing')" />
        </div>

        <InlineError
          v-else-if="auth.error"
          :title="t('auth.errorTitle')"
          :message="auth.error"
          :retry-label="t('auth.retry')"
          @retry="retryAuth"
        />

        <div v-else-if="!auth.authenticated" class="shellState">
          <AppSpinner :label="t('auth.signingIn')" />
        </div>

        <slot v-else />
      </main>
    </div>

    <div v-if="ui.toasts.length" class="toasts" aria-live="polite">
      <div
        v-for="toast in ui.toasts"
        :key="toast.id"
        class="toast"
        :class="`toast--${toast.tone}`"
      >
        <span class="toast__message">{{ toast.message }}</span>
        <button
          class="toast__close"
          type="button"
          :title="t('common.dismiss')"
          :aria-label="t('common.dismiss')"
          @click="ui.dismiss(toast.id)"
        >
          <X :size="13" :stroke-width="1.8" aria-hidden="true" />
        </button>
      </div>
    </div>

    <GuidedTour v-model="tourOpen" />
  </div>
</template>

<script setup>
import {
  AlertTriangle,
  Boxes,
  CircleHelp,
  KeyRound,
  LayoutDashboard,
  LogOut,
  Moon,
  ScrollText,
  Settings,
  Sun,
  X,
} from "@lucide/vue";
import { computed, ref, watch } from "vue";
import { RouterLink, useRoute } from "vue-router";
import { useI18n } from "vue-i18n";

import AppSpinner from "@/components/AppSpinner.vue";
import GuidedTour from "@/components/GuidedTour.vue";
import InlineError from "@/components/InlineError.vue";
import StatusDot from "@/components/StatusDot.vue";
import { APP_BASE_PATH, APP_ENV } from "@/config";
import { gatewayHealthKey, gatewayHealthTone } from "@/utils/format";
import { useAuthStore } from "@/stores/auth";
import { useConfigStore } from "@/stores/config";
import { useServicesStore } from "@/stores/services";
import { useThemeStore } from "@/stores/theme";
import { useUiStore } from "@/stores/ui";

const { t } = useI18n();
const route = useRoute();
const theme = useThemeStore();
const auth = useAuthStore();
const config = useConfigStore();
const servicesStore = useServicesStore();
const ui = useUiStore();

const tourOpen = ref(false);

watch(
  () => auth.authenticated,
  (signedIn) => {
    if (signedIn) config.load().catch(() => {});
  },
  { immediate: true },
);

const logoUrl = `${APP_BASE_PATH}vindegis-mark.svg`;

const themeLabel = computed(() =>
  t(theme.isDark ? "topbar.switchToLight" : "topbar.switchToDark"),
);

const roleLabel = computed(() =>
  auth.role ? t(`auth.roles.${auth.role}`) : t("auth.roles.none"),
);

const routeCount = computed(() =>
  servicesStore.services
    .filter((service) => service.enabled)
    .reduce((total, service) => {
      const endpoints = Array.isArray(service.endpoints) ? service.endpoints : [];
      const routed = endpoints.filter((endpoint) => endpoint.kind !== "tcp").length;
      return total + (routed || (service.route ? 1 : 0));
    }, 0),
);

const allItems = [
  { to: "/", icon: LayoutDashboard, label: "nav.dashboard", tour: "nav-dashboard" },
  { to: "/services", icon: Boxes, label: "nav.services", tour: "nav-services" },
  {
    to: "/access",
    icon: KeyRound,
    label: "nav.access",
    role: "admin",
    tour: "nav-access",
  },
  { to: "/audit", icon: ScrollText, label: "nav.audit", tour: "nav-audit" },
  {
    to: "/settings",
    icon: Settings,
    label: "nav.settings",
    role: "admin",
    tour: "nav-settings",
  },
];

const items = computed(() =>
  allItems
    .filter((item) => !item.role || auth.hasRole(item.role))
    .map((item) => ({ ...item, label: t(item.label) })),
);

watch(
  () => [auth.authenticated, auth.error],
  ([authenticated, authError]) => {
    if (!authenticated || authError) return;
    servicesStore.loadServices().catch(() => {});
    servicesStore.loadGatewayHealth();
  },
  { immediate: true },
);

function isActive(item) {
  return item.to === "/" ? route.path === "/" : route.path.startsWith(item.to);
}

function retryAuth() {
  auth.retry().catch(() => {});
}

function signOut() {
  auth.logout().catch(() => {});
}
</script>

<style scoped lang="scss">
.shell {
  display: grid;
  grid-template-columns: var(--rail-w) minmax(0, 1fr);
  height: 100%;
}

.rail {
  display: flex;
  flex-direction: column;
  min-height: 0;
  background: var(--rail);
  color: var(--rail-ink);
}

.brand {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 20px 18px 18px;
  border-bottom: 1px solid rgba(255, 255, 255, 0.08);
}

.brand__logo {
  flex: none;
  width: 40px;
  height: 40px;
  border-radius: 50%;
  box-shadow: 0 0 0 1px rgba(255, 255, 255, 0.18);
}

.brand__text {
  display: flex;
  flex-direction: column;
  line-height: 1.1;
  min-width: 0;

  strong {
    font-size: 14.5px;
    font-weight: 600;
    letter-spacing: -0.005em;
  }

  small {
    margin-top: 3px;
    color: var(--rail-muted);
    font-size: 10px;
    letter-spacing: 0.1em;
    text-transform: uppercase;
  }
}

.nav {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 14px 10px;
}

.nav__item {
  display: flex;
  align-items: center;
  gap: 10px;
  height: 36px;
  padding: 0 10px;
  border-left: 2px solid transparent;
  color: var(--rail-muted);
  font-size: 13px;
  transition:
    background-color 0.12s ease,
    color 0.12s ease;

  &:hover {
    background: rgba(255, 255, 255, 0.04);
    color: var(--rail-ink);
  }

  &.is-active {
    border-left-color: var(--accent-rail);
    background: rgba(255, 255, 255, 0.06);
    color: var(--rail-ink);
  }
}

.rail__foot {
  display: flex;
  align-items: center;
  gap: 9px;
  margin-top: auto;
  padding: 14px 18px;
  border-top: 1px solid rgba(255, 255, 255, 0.08);
}

.avatar {
  display: grid;
  place-items: center;
  width: 26px;
  height: 26px;
  border: 1px solid rgba(255, 255, 255, 0.12);
  background: var(--rail-2);
  color: var(--rail-ink);
  font-size: 10px;
}

.rail__user {
  display: flex;
  flex-direction: column;
  min-width: 0;
  line-height: 1.2;

  strong {
    overflow: hidden;
    color: var(--rail-ink);
    font-size: 12px;
    font-weight: 500;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  small {
    margin-top: 2px;
    color: var(--rail-muted);
    font-size: 10.5px;
  }
}

.rail__signout {
  display: grid;
  place-items: center;
  width: 24px;
  height: 24px;
  margin-left: auto;
  padding: 0;
  border: 1px solid transparent;
  border-radius: var(--radius);
  background: transparent;
  color: var(--rail-muted);
  cursor: pointer;

  &:hover {
    border-color: rgba(255, 255, 255, 0.14);
    background: rgba(255, 255, 255, 0.05);
    color: var(--rail-ink);
  }
}

.rail__signoutLabel {
  display: none;
}

.main {
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
}

.topbar {
  display: flex;
  flex: none;
  align-items: center;
  justify-content: space-between;
  height: 48px;
  padding: 0 24px;
  border-bottom: 1px solid var(--line);
  background: var(--surface);
  color: var(--ink-2);
  font-size: 12px;
}

.topbar__env {
  color: var(--ink-3);
  font-size: 10.5px;
  letter-spacing: 0.08em;
  text-transform: uppercase;
}

.topbar__right {
  display: flex;
  align-items: center;
  gap: 18px;
}

.topbar__count,
.topbar__version {
  color: var(--ink-2);
  font-size: 11.5px;
}

.topbar__pending {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 3px 9px;
  border: 1px solid var(--warn);
  border-left-width: 3px;
  border-radius: var(--radius);
  background: var(--surface-2);
  color: var(--ink);
  font-size: 11px;
  line-height: 1.4;
  white-space: nowrap;

  &:hover {
    background: var(--surface);
    color: var(--ink);
  }
}

.topbar__help,
.themeToggle {
  display: grid;
  place-items: center;
  width: 26px;
  height: 26px;
  padding: 0;
  border: 1px solid transparent;
  border-radius: var(--radius);
  background: transparent;
  color: var(--ink-2);
  cursor: pointer;

  &:hover {
    border-color: var(--line);
    background: var(--surface-2);
    color: var(--ink);
  }
}

.content {
  flex: 1;
  min-height: 0;
  overflow: auto;
  overflow: overlay;
  overscroll-behavior: contain;
  padding: 24px 28px 48px;
}

.shellState {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 180px;
  padding: 32px;
}

.toasts {
  position: fixed;
  right: 20px;
  bottom: 20px;
  z-index: 50;
  display: flex;
  flex-direction: column;
  gap: 8px;
  width: min(360px, calc(100vw - 32px));
}

.toast {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 10px 12px;
  border: 1px solid var(--line-strong);
  border-left-width: 3px;
  border-radius: var(--radius);
  background: var(--surface);
  box-shadow: var(--shadow-pop);
  color: var(--ink);
  font-size: 12.5px;
}

.toast--error {
  border-left-color: var(--err);
}

.toast--info {
  border-left-color: var(--accent);
}

.toast__message {
  flex: 1;
  min-width: 0;
  overflow-wrap: anywhere;
}

.toast__close {
  display: grid;
  place-items: center;
  flex: none;
  width: 20px;
  height: 20px;
  padding: 0;
  border: 0;
  border-radius: var(--radius);
  background: transparent;
  color: var(--ink-3);
  cursor: pointer;

  &:hover {
    background: var(--surface-2);
    color: var(--ink);
  }
}

@media (max-width: 900px) {
  .shell {
    grid-template-columns: 64px minmax(0, 1fr);
  }

  .brand {
    justify-content: center;
    padding: 16px 0;
  }

  .brand__logo {
    width: 34px;
    height: 34px;
  }

  .brand__text,
  .nav__label,
  .rail__user {
    display: none;
  }

  .nav {
    padding: 10px 8px;
  }

  .nav__item {
    justify-content: center;
    padding: 0;
    border-left: 0;
  }

  .rail__foot {
    flex-direction: column;
    justify-content: center;
    gap: 8px;
    padding: 12px 0;
  }

  .rail__signout {
    margin-left: 0;
  }

  .topbar {
    padding: 0 16px;
  }

  .topbar__count {
    display: none;
  }

  .content {
    padding: 16px;
  }

  .toasts {
    right: 16px;
    bottom: 16px;
  }
}
</style>
