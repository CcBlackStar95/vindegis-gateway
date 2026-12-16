import { createRouter, createWebHistory } from "vue-router";

import { APP_BASE_PATH } from "@/config";
import i18n from "@/i18n";
import { useAuthStore } from "@/stores/auth";
import { useUiStore } from "@/stores/ui";

const routes = [
  {
    path: "/",
    name: "dashboard",
    component: () => import("@/views/DashboardView.vue"),
    meta: { titleKey: "dashboard.title" },
  },
  {
    path: "/services",
    name: "services",
    component: () => import("@/views/ServicesView.vue"),
    meta: { titleKey: "services.title" },
  },
  {
    path: "/services/:slug",
    name: "service-detail",
    component: () => import("@/views/ServiceDetailView.vue"),
    meta: { titleKey: "services.title" },
  },
  {
    path: "/access",
    name: "access",
    component: () => import("@/views/AccessView.vue"),
    meta: { titleKey: "access.title", role: "admin" },
  },
  {
    path: "/audit",
    name: "audit",
    component: () => import("@/views/AuditView.vue"),
    meta: { titleKey: "audit.title" },
  },
  {
    path: "/settings",
    name: "settings",
    component: () => import("@/views/SettingsView.vue"),
    meta: { titleKey: "settings.title", role: "admin" },
  },
  {
    path: "/:pathMatch(.*)*",
    name: "not-found",
    component: () => import("@/views/NotFoundView.vue"),
    meta: { titleKey: "errors.notFound" },
  },
];

const router = createRouter({
  history: createWebHistory(APP_BASE_PATH),
  routes,
});

router.beforeEach(async (to) => {
  const auth = useAuthStore();
  await auth.ensure();

  if (auth.keycloakEnabled && !auth.authenticated && !auth.error) {
    auth.login().catch(() => {});
    return false;
  }

  if (!auth.error && to.meta.role && !auth.hasRole(to.meta.role)) {
    const ui = useUiStore();
    ui.notify(
      i18n.global.t("auth.forbidden", {
        role: i18n.global.t(`auth.roles.${to.meta.role}`),
      }),
      "error",
    );
    return { name: "dashboard" };
  }

  return true;
});

router.afterEach((to) => {
  useAuthStore().cleanOAuthCallback();

  const key = to.meta.titleKey;
  document.title = key
    ? `${i18n.global.t(key)} - ${i18n.global.t("app.name")} ${i18n.global.t("app.product")}`
    : `${i18n.global.t("app.name")} ${i18n.global.t("app.product")}`;
});

export default router;
