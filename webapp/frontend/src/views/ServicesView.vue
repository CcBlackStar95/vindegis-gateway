<template>
  <PageHeader
    :eyebrow="t('services.eyebrow')"
    :title="t('services.title')"
    :description="t('services.description')"
  >
    <template #actions>
      <AppButton
        v-if="auth.isAdmin"
        variant="primary"
        data-tour="create-service"
        @click="openCreate"
      >
        <Plus :size="14" :stroke-width="1.8" aria-hidden="true" />
        {{ t("services.new") }}
      </AppButton>
      <AppButton :disabled="listLoading" @click="refresh">
        <RefreshCw :size="14" :stroke-width="1.8" aria-hidden="true" />
        {{ t("services.refresh") }}
      </AppButton>
      <AppButton
        v-if="hasTunnelServices"
        data-tour="client-compose"
        :disabled="clientBusy"
        @click="downloadClientCompose"
      >
        <Download :size="14" :stroke-width="1.8" aria-hidden="true" />
        {{ clientBusy ? t("services.clientComposeBusy") : t("services.clientCompose") }}
      </AppButton>
      <AppButton
        v-if="auth.isAdmin"
        :disabled="Boolean(gatewayBusy)"
        @click="validateRoutes"
      >
        {{ gatewayBusy === "validate" ? t("services.gateway.validating") : t("services.gateway.validate") }}
      </AppButton>
      <AppButton
        v-if="auth.isAdmin"
        variant="primary"
        data-tour="apply-routes"
        :disabled="Boolean(gatewayBusy)"
        @click="applyRoutes"
      >
        {{ gatewayBusy === "apply" ? t("services.gateway.applying") : t("services.gateway.apply") }}
      </AppButton>
    </template>
  </PageHeader>

  <div v-if="needsApply" class="applyBanner" role="status">
    <span class="applyBanner__text">{{ t("services.gateway.pending") }}</span>
    <AppButton
      v-if="auth.isAdmin"
      variant="primary"
      size="sm"
      :disabled="Boolean(gatewayBusy)"
      @click="applyRoutes"
    >
      {{ gatewayBusy === "apply" ? t("services.gateway.applying") : t("services.gateway.apply") }}
    </AppButton>
  </div>

  <InlineError
    v-if="listError"
    class="servicesError"
    :title="t('services.loadError')"
    :message="listError"
    :retry-label="t('services.refresh')"
    @retry="refresh"
  />

  <Panel v-if="listLoading && !services.length" class="servicesLoading">
    <AppSpinner :label="t('services.loading')" />
  </Panel>

  <Panel v-else-if="services.length" flush>
    <ServiceTable :services="services" :statuses="statuses" />
  </Panel>

  <Panel v-else-if="!listError" flush>
    <EmptyState :title="t('services.empty')" :description="t('services.emptyHint')">
      <AppButton v-if="auth.isAdmin" variant="primary" @click="openCreate">
        {{ t("services.new") }}
      </AppButton>
    </EmptyState>
  </Panel>

  <ServiceForm v-model:open="formOpen" :service="editing" @saved="onSaved" />
</template>

<script setup>
import { Download, Plus, RefreshCw } from "@lucide/vue";
import { computed, onMounted, ref } from "vue";
import { useI18n } from "vue-i18n";

import { fetchClientCompose } from "@/api/client";
import { normalizeError } from "@/api/http";
import AppButton from "@/components/AppButton.vue";
import AppSpinner from "@/components/AppSpinner.vue";
import EmptyState from "@/components/EmptyState.vue";
import InlineError from "@/components/InlineError.vue";
import PageHeader from "@/components/PageHeader.vue";
import Panel from "@/components/Panel.vue";
import ServiceForm from "@/components/ServiceForm.vue";
import ServiceTable from "@/components/ServiceTable.vue";
import { useAuthStore } from "@/stores/auth";
import { useServicesStore } from "@/stores/services";
import { useUiStore } from "@/stores/ui";

const { t } = useI18n();
const auth = useAuthStore();
const store = useServicesStore();
const ui = useUiStore();

const listLoading = ref(true);
const listError = ref("");
const gatewayBusy = ref("");
const clientBusy = ref(false);
const formOpen = ref(false);
const editing = ref(null);

const services = computed(() => store.services);
const statuses = computed(() => store.statuses);
const needsApply = computed(() => store.routesDirty);
const hasTunnelServices = computed(() =>
  services.value.some(
    (service) =>
      service.enabled !== false &&
      (service.endpoints || []).some((endpoint) => endpoint.tunnel_enabled),
  ),
);

async function load() {
  listLoading.value = true;
  listError.value = "";
  try {
    await store.loadServices();
    await store.loadStatuses();
  } catch (err) {
    listError.value = normalizeError(err).message;
  } finally {
    listLoading.value = false;
  }
}

function refresh() {
  load();
}

function openCreate() {
  editing.value = null;
  formOpen.value = true;
}

function isManagedService(value) {
  if (!value) return false;
  return value.managed ?? Boolean(value.image);
}

async function onSaved(saved) {
  if (!saved?.id) return;
  if (editing.value?.id) editing.value = saved;
  if (!isManagedService(saved)) return;
  try {
    await store.loadStatus(saved.id);
  } catch {
    listError.value = t("services.statusError");
  }
}

function outputText(value) {
  return value || t("common.none");
}

async function downloadClientCompose() {
  if (clientBusy.value) return;
  clientBusy.value = true;
  try {
    const text = await fetchClientCompose();
    const blob = new Blob([text], { type: "application/yaml;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "docker-compose.yml";
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    ui.notify(t("services.clientComposeDownloaded"), "info");
  } catch (err) {
    const normalized = normalizeError(err);
    if (
      normalized.code === "no_client_services" ||
      normalized.code === "no_tunnel_services"
    ) {
      ui.notify(t("services.clientComposeEmpty"), "error", 10000);
    } else {
      ui.notify(
        t("services.clientComposeError", { message: normalized.message }),
        "error",
        10000,
      );
    }
  } finally {
    clientBusy.value = false;
  }
}

async function validateRoutes() {
  if (gatewayBusy.value) return;
  gatewayBusy.value = "validate";
  try {
    const result = await store.validateGateway();
    if (result.valid) {
      ui.notify(t("services.gateway.valid", { count: result.route_count }), "info");
    } else {
      ui.notify(
        t("services.gateway.invalid", { output: outputText(result.output) }),
        "error",
        12000,
      );
    }
  } catch (err) {
    const normalized = normalizeError(err);
    ui.notify(
      `${normalized.message} ${outputText(normalized.payload?.output)}`,
      "error",
      12000,
    );
  } finally {
    gatewayBusy.value = "";
  }
}

async function applyRoutes() {
  if (gatewayBusy.value) return;
  gatewayBusy.value = "apply";
  try {
    const result = await store.applyGateway();
    if (!result.applied || result.rolled_back) {
      const detail = [
        result.rolled_back ? t("services.gateway.rolledBack") : "",
        outputText(result.output),
      ]
        .filter(Boolean)
        .join(" ");
      ui.notify(
        t("services.gateway.applyFailed", { output: detail }),
        "error",
        12000,
      );
    } else {
      ui.notify(
        t("services.gateway.applied", { count: result.route_count, health: result.health }),
        "info",
      );
    }
  } catch (err) {
    const normalized = normalizeError(err);
    const rolledBack = normalized.payload?.rolled_back
      ? t("services.gateway.rolledBack")
      : "";
    ui.notify(
      `${normalized.message} ${rolledBack} ${outputText(normalized.payload?.output)}`.trim(),
      "error",
      12000,
    );
  } finally {
    gatewayBusy.value = "";
  }
}

onMounted(load);
</script>

<style scoped lang="scss">
.applyBanner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  margin-bottom: 14px;
  padding: 10px 14px;
  border: 1px solid var(--warn);
  border-left-width: 3px;
  border-radius: var(--radius);
  background: var(--surface);
}

:deep(.pageHeader__actions) {
  flex-wrap: wrap;
  justify-content: flex-end;
}

.applyBanner__text {
  color: var(--ink);
  font-size: 12.5px;
}

.servicesError {
  margin-bottom: 14px;
}

.servicesLoading {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 140px;
}
</style>
