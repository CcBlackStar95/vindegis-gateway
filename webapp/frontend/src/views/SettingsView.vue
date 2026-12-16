<template>
  <PageHeader
    :eyebrow="t('settings.eyebrow')"
    :title="t('settings.title')"
    :description="t('settings.description')"
  >
    <template #actions>
      <AppButton :disabled="loading" @click="load">
        <RefreshCw :size="14" :stroke-width="1.8" aria-hidden="true" />
        {{ t("settings.refresh") }}
      </AppButton>
    </template>
  </PageHeader>

  <InlineError
    v-if="error"
    class="settingsError"
    :title="t('settings.loadError')"
    :message="error"
    :retry-label="t('common.retry')"
    @retry="load"
  />

  <Panel v-if="loading && !loadedOnce" class="settingsState">
    <AppSpinner :label="t('settings.loading')" />
  </Panel>

  <template v-else>
    <div v-if="config" class="columns">
      <Panel :title="t('settings.application')">
        <dl class="defs">
          <div class="defs__row">
            <dt>{{ t("settings.appName") }}</dt>
            <dd class="mono">{{ config.app_name || t("common.none") }}</dd>
          </div>
          <div class="defs__row">
            <dt>{{ t("settings.environment") }}</dt>
            <dd class="mono">{{ config.environment || t("common.none") }}</dd>
          </div>
          <div class="defs__row">
            <dt>{{ t("settings.version") }}</dt>
            <dd class="mono">{{ config.version || t("common.none") }}</dd>
          </div>
          <div class="defs__row">
            <dt>{{ t("settings.basePath") }}</dt>
            <dd class="mono">{{ config.base_path || t("common.none") }}</dd>
          </div>
          <div class="defs__row">
            <dt>{{ t("settings.serviceRoot") }}</dt>
            <dd class="mono">{{ config.service_root || t("common.none") }}</dd>
          </div>
          <div class="defs__row">
            <dt>{{ t("settings.serviceNetwork") }}</dt>
            <dd class="mono">{{ config.service_network || t("common.none") }}</dd>
          </div>
          <div class="defs__row">
            <dt>{{ t("settings.gatewayContainer") }}</dt>
            <dd class="mono">{{ config.gateway_container || t("common.none") }}</dd>
          </div>
          <div class="defs__row">
            <dt>{{ t("settings.routesFile") }}</dt>
            <dd class="mono">{{ config.gateway_routes_path || t("common.none") }}</dd>
          </div>
          <div class="defs__row">
            <dt>{{ t("settings.dockerBinary") }}</dt>
            <dd class="mono">{{ config.docker_binary || t("common.none") }}</dd>
          </div>
          <div class="defs__row">
            <dt>{{ t("settings.gatewayTimeout") }}</dt>
            <dd class="mono">{{ t("settings.seconds", { value: config.gateway_timeout_seconds }) }}</dd>
          </div>
          <div class="defs__row">
            <dt>{{ t("settings.composeTimeout") }}</dt>
            <dd class="mono">{{ t("settings.seconds", { value: config.compose_timeout_seconds }) }}</dd>
          </div>
        </dl>

        <h3 class="sectionHead">{{ t("settings.keycloakTitle") }}</h3>
        <dl class="defs">
          <div class="defs__row">
            <dt>{{ t("settings.keycloakIssuer") }}</dt>
            <dd class="mono">{{ config.keycloak_issuer || t("settings.notConfigured") }}</dd>
          </div>
          <div class="defs__row">
            <dt>{{ t("settings.keycloakRealm") }}</dt>
            <dd class="mono">{{ config.keycloak_realm || t("settings.notConfigured") }}</dd>
          </div>
          <div class="defs__row">
            <dt>{{ t("settings.keycloakClient") }}</dt>
            <dd class="mono">{{ config.keycloak_client_id || t("settings.notConfigured") }}</dd>
          </div>
          <div class="defs__row">
            <dt>{{ t("settings.authConfigured") }}</dt>
            <dd class="mono">{{ boolLabel(config.auth_configured) }}</dd>
          </div>
          <div class="defs__row">
            <dt>{{ t("settings.keycloakAdminConfigured") }}</dt>
            <dd class="mono">{{ boolLabel(config.keycloak_admin_configured) }}</dd>
          </div>
          <div class="defs__row">
            <dt>{{ t("settings.secretConfigured") }}</dt>
            <dd class="mono">{{ boolLabel(config.secret_key_configured) }}</dd>
          </div>
        </dl>

        <h3 class="sectionHead">{{ t("settings.panelRoles") }}</h3>
        <dl class="defs">
          <div class="defs__row">
            <dt>{{ t("auth.roles.admin") }}</dt>
            <dd class="mono">{{ panelRole("admin") }}</dd>
          </div>
          <div class="defs__row">
            <dt>{{ t("auth.roles.operator") }}</dt>
            <dd class="mono">{{ panelRole("operator") }}</dd>
          </div>
          <div class="defs__row">
            <dt>{{ t("auth.roles.viewer") }}</dt>
            <dd class="mono">{{ panelRole("viewer") }}</dd>
          </div>
        </dl>
      </Panel>

      <Panel :title="t('settings.gatewayTitle')">
        <template #actions>
          <AppButton size="sm" :disabled="gatewayLoading" @click="refreshGateway">
            {{ gatewayLoading ? t("settings.gateway.refreshing") : t("settings.gateway.refresh") }}
          </AppButton>
        </template>

        <InlineError
          v-if="gatewayError"
          class="gatewayError"
          :title="t('settings.gateway.loadError')"
          :message="gatewayError"
          :retry-label="t('common.retry')"
          @retry="refreshGateway"
        />

        <template v-else>
          <dl class="defs">
            <div class="defs__row">
              <dt>{{ t("settings.gateway.configFile") }}</dt>
              <dd class="mono">{{ gateway?.config_file || t("common.none") }}</dd>
            </div>
            <div class="defs__row">
              <dt>{{ t("settings.gateway.configExists") }}</dt>
              <dd class="mono">{{ boolLabel(gateway?.config_exists) }}</dd>
            </div>
            <div class="defs__row">
              <dt>{{ t("settings.gateway.health") }}</dt>
              <dd>
                <StatusDot
                  :tone="gatewayHealthTone(gateway?.health)"
                  :label="t(gatewayHealthKey(gateway?.health))"
                />
              </dd>
            </div>
            <div class="defs__row">
              <dt>{{ t("settings.gateway.routeCount") }}</dt>
              <dd class="mono">{{ gateway?.route_count ?? t("common.none") }}</dd>
            </div>
            <div class="defs__row">
              <dt>{{ t("settings.gateway.lastApply") }}</dt>
              <dd class="mono">{{ formatDate(gateway?.last_apply_at, locale) || t("common.none") }}</dd>
            </div>
            <div class="defs__row">
              <dt>{{ t("settings.gateway.lastResult") }}</dt>
              <dd class="mono">
                {{ gateway?.last_apply_result ? resultLabel(gateway.last_apply_result) : t("common.none") }}
              </dd>
            </div>
          </dl>

          <p v-if="gateway?.detail" class="gatewayDetail">{{ gateway.detail }}</p>

          <div class="gatewayActions">
            <p class="gatewayActions__hint">
              {{ auth.isAdmin ? t("settings.gateway.actionsHint") : t("common.readOnly") }}
            </p>
            <div v-if="auth.isAdmin" class="gatewayActions__buttons">
              <AppButton :disabled="Boolean(gatewayBusy)" @click="validate">
                {{
                  gatewayBusy === "validate"
                    ? t("services.gateway.validating")
                    : t("services.gateway.validate")
                }}
              </AppButton>
              <AppButton
                variant="primary"
                :disabled="Boolean(gatewayBusy)"
                @click="apply"
              >
                {{
                  gatewayBusy === "apply"
                    ? t("services.gateway.applying")
                    : t("services.gateway.apply")
                }}
              </AppButton>
            </div>
          </div>
        </template>
      </Panel>
    </div>
  </template>
</template>

<script setup>
import { RefreshCw } from "@lucide/vue";
import { onMounted, ref } from "vue";
import { useI18n } from "vue-i18n";

import { applyGateway, getGatewayStatus, validateGateway } from "@/api/gateway";
import { normalizeError } from "@/api/http";
import { getSettings } from "@/api/settings";
import AppButton from "@/components/AppButton.vue";
import AppSpinner from "@/components/AppSpinner.vue";
import InlineError from "@/components/InlineError.vue";
import PageHeader from "@/components/PageHeader.vue";
import Panel from "@/components/Panel.vue";
import StatusDot from "@/components/StatusDot.vue";
import { useAuthStore } from "@/stores/auth";
import { useUiStore } from "@/stores/ui";
import {
  formatDate,
  gatewayHealthKey,
  gatewayHealthTone,
} from "@/utils/format";

const { t, locale } = useI18n();
const auth = useAuthStore();
const ui = useUiStore();

const config = ref(null);
const gateway = ref(null);
const loading = ref(true);
const loadedOnce = ref(false);
const error = ref("");
const gatewayLoading = ref(false);
const gatewayError = ref("");
const gatewayBusy = ref("");

function boolLabel(value) {
  return value ? t("common.yes") : t("common.no");
}

function panelRole(level) {
  return config.value?.panel_roles?.[level] || t("common.none");
}

function resultLabel(result) {
  return result === "ok" ? t("status.succeeded") : t("status.failed");
}

function outputText(value) {
  return value || t("common.none");
}

async function load() {
  loading.value = true;
  error.value = "";
  gatewayError.value = "";

  const [settingsResult, gatewayResult] = await Promise.allSettled([
    getSettings(),
    getGatewayStatus(),
  ]);

  const problems = [];

  if (settingsResult.status === "fulfilled") {
    config.value = settingsResult.value;
  } else {
    config.value = null;
    problems.push(normalizeError(settingsResult.reason).message);
  }

  if (gatewayResult.status === "fulfilled") {
    gateway.value = gatewayResult.value;
  } else {
    gateway.value = null;
    gatewayError.value = normalizeError(gatewayResult.reason).message;
  }

  error.value = problems.filter(Boolean).join(" ");
  loadedOnce.value = true;
  loading.value = false;
}

async function refreshGateway() {
  gatewayLoading.value = true;
  gatewayError.value = "";
  try {
    gateway.value = await getGatewayStatus();
  } catch (err) {
    gateway.value = null;
    gatewayError.value = normalizeError(err).message;
  } finally {
    gatewayLoading.value = false;
  }
}

async function validate() {
  if (gatewayBusy.value) return;
  gatewayBusy.value = "validate";
  let succeeded = false;
  try {
    const result = await validateGateway();
    succeeded = true;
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
      t("settings.gateway.validateError", {
        message: normalized.message,
        output: outputText(normalized.payload?.output),
      }),
      "error",
      12000,
    );
  } finally {
    gatewayBusy.value = "";
  }
  if (succeeded) await refreshGateway();
}

async function apply() {
  if (gatewayBusy.value) return;
  gatewayBusy.value = "apply";
  try {
    const result = await applyGateway();
    if (!result.applied || result.rolled_back) {
      const detail = [
        result.rolled_back ? t("services.gateway.rolledBack") : "",
        outputText(result.output),
      ]
        .filter(Boolean)
        .join(" ");
      ui.notify(t("services.gateway.applyFailed", { output: detail }), "error", 12000);
    } else {
      ui.notify(
        t("services.gateway.applied", {
          count: result.route_count,
          health: t(gatewayHealthKey(result.health)),
        }),
        "info",
      );
    }
  } catch (err) {
    const normalized = normalizeError(err);
    const rolledBack = normalized.payload?.rolled_back
      ? t("services.gateway.rolledBack")
      : "";
    const detail = [rolledBack, outputText(normalized.payload?.output)]
      .filter(Boolean)
      .join(" ");
    ui.notify(
      t("settings.gateway.applyError", { message: normalized.message, output: detail }),
      "error",
      12000,
    );
  } finally {
    gatewayBusy.value = "";
  }
  await refreshGateway();
}

onMounted(load);
</script>

<style scoped lang="scss">
.settingsError {
  margin-bottom: 14px;
}

.settingsState {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 140px;
}

.columns {
  display: grid;
  grid-template-columns: minmax(0, 1.35fr) minmax(0, 1fr);
  align-items: start;
  gap: 16px;
}

.sectionHead {
  margin: 18px 0 2px;
  padding-top: 14px;
  border-top: 1px solid var(--line);
  color: var(--ink-2);
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.06em;
  text-transform: uppercase;
}

.defs {
  display: flex;
  flex-direction: column;
}

.defs__row {
  display: flex;
  justify-content: space-between;
  gap: 16px;
  padding: 9px 0;
  border-bottom: 1px solid var(--line);

  &:last-child {
    border-bottom: 0;
  }

  dt {
    color: var(--ink-2);
    font-size: 12px;
  }

  dd {
    overflow: hidden;
    color: var(--ink);
    font-size: 12px;
    text-align: right;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
}

.gatewayError {
  margin-bottom: 12px;
}

.gatewayDetail {
  margin-top: 10px;
  padding: 8px 10px;
  border-left: 2px solid var(--err);
  background: var(--danger-soft);
  color: var(--err);
  font-size: 11.5px;
  overflow-wrap: anywhere;
}

.gatewayActions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 12px;
  margin-top: 16px;
  padding-top: 14px;
  border-top: 1px solid var(--line);
}

.gatewayActions__hint {
  flex: 1;
  min-width: 180px;
  color: var(--ink-3);
  font-size: 11.5px;
}

.gatewayActions__buttons {
  display: flex;
  gap: 8px;
}

@media (max-width: 900px) {
  .columns {
    grid-template-columns: minmax(0, 1fr);
  }
}

@media (max-width: 600px) {
  .defs__row {
    flex-direction: column;
    gap: 2px;

    dd {
      overflow: visible;
      text-align: left;
      text-overflow: clip;
      white-space: normal;
      overflow-wrap: anywhere;
    }
  }
}
</style>
