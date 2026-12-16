<template>
  <PageHeader
    :eyebrow="t('dashboard.eyebrow')"
    :title="t('dashboard.title')"
    :description="t('dashboard.description')"
  >
    <template #actions>
      <AppButton :disabled="loading" @click="load">
        <RefreshCw :size="14" :stroke-width="1.8" aria-hidden="true" />
        {{ t("dashboard.refresh") }}
      </AppButton>
    </template>
  </PageHeader>

  <InlineError
    v-if="error"
    class="dashboardError"
    :title="t('dashboard.loadError')"
    :message="error"
    :retry-label="t('common.retry')"
    @retry="load"
  />

  <Panel v-if="loading && !loadedOnce" class="dashboardLoading">
    <AppSpinner :label="t('dashboard.loading')" />
  </Panel>

  <template v-else>
    <section class="summary" :aria-label="t('dashboard.summaryLabel')">
      <div class="summary__item">
        <span class="summary__label">{{ t("dashboard.summaryServices") }}</span>
        <strong class="mono">{{ services.length }}</strong>
      </div>
      <div class="summary__item">
        <span class="summary__label">{{ t("dashboard.summaryRoutes") }}</span>
        <strong class="mono">{{ routeCount }}</strong>
      </div>
      <div class="summary__item">
        <span class="summary__label">{{ t("dashboard.summaryChanges") }}</span>
        <strong class="mono">{{ changeCount }}</strong>
      </div>
    </section>

    <Panel :title="t('dashboard.servicesTitle')" flush>
      <template #actions>
        <RouterLink to="/services" class="link">{{ t("dashboard.viewServices") }}</RouterLink>
      </template>
      <ServiceTable v-if="services.length" :services="services" :statuses="statuses" />
      <EmptyState
        v-else
        :title="t('dashboard.servicesEmpty')"
        :description="t('dashboard.servicesEmptyHint')"
      />
    </Panel>

    <div class="columns">
      <Panel :title="t('dashboard.activityTitle')">
        <div class="activityHead">
          <span class="activityHead__hint">{{ t("dashboard.activityHint") }}</span>
          <RouterLink to="/audit" class="link">{{ t("dashboard.viewAudit") }}</RouterLink>
        </div>
        <EmptyState
          v-if="!activity.length"
          :title="t('dashboard.activityEmpty')"
          :description="t('dashboard.activityEmptyHint')"
        />
        <ol v-else class="activity">
          <li v-for="entry in activity" :key="entry.id" class="activity__item">
            <StatusDot
              :tone="entry.result === 'ok' ? 'ok' : 'err'"
              :label="t(entry.result === 'ok' ? 'status.succeeded' : 'status.failed')"
            />
            <div class="activity__text">
              <span>{{ actionLabel(entry.action) }}</span>
              <span class="mono">{{ targetLabel(entry) }}</span>
              <span class="activity__actor mono">{{ actorLabel(entry) }}</span>
            </div>
            <time class="activity__time mono" :datetime="entry.created_at">
              {{ formatDate(entry.created_at, locale) }}
            </time>
          </li>
        </ol>
      </Panel>

      <Panel :title="t('dashboard.gatewayTitle')">
        <p class="gatewayHint">{{ t("dashboard.gatewayHint") }}</p>
        <dl class="facts">
          <div class="facts__row">
            <dt>{{ t("dashboard.container") }}</dt>
            <dd class="mono">{{ gateway?.container || t("common.none") }}</dd>
          </div>
          <div class="facts__row">
            <dt>{{ t("dashboard.configFile") }}</dt>
            <dd class="mono">{{ gateway?.config_file || t("common.none") }}</dd>
          </div>
          <div class="facts__row">
            <dt>{{ t("dashboard.configExists") }}</dt>
            <dd class="mono">{{ gateway?.config_exists ? t("common.yes") : t("common.no") }}</dd>
          </div>
          <div class="facts__row">
            <dt>{{ t("dashboard.routeCount") }}</dt>
            <dd class="mono">{{ routeCount }}</dd>
          </div>
          <div class="facts__row">
            <dt>{{ t("dashboard.health") }}</dt>
            <dd>
              <StatusDot
                :tone="gatewayHealthTone(gateway?.health)"
                :label="t(gatewayHealthKey(gateway?.health))"
              />
            </dd>
          </div>
          <div class="facts__row">
            <dt>{{ t("dashboard.lastApply") }}</dt>
            <dd class="mono">{{ formatDate(gateway?.last_apply_at, locale) || t("common.none") }}</dd>
          </div>
          <div class="facts__row">
            <dt>{{ t("dashboard.lastApplyResult") }}</dt>
            <dd class="mono">
              {{ gateway?.last_apply_result ? resultLabel(gateway.last_apply_result) : t("common.none") }}
            </dd>
          </div>
        </dl>
      </Panel>
    </div>
  </template>
</template>

<script setup>
import { RefreshCw } from "@lucide/vue";
import { computed, onMounted, ref } from "vue";
import { useI18n } from "vue-i18n";
import { RouterLink } from "vue-router";

import { listAudit } from "@/api/audit";
import { getGatewayStatus } from "@/api/gateway";
import { normalizeError } from "@/api/http";
import AppButton from "@/components/AppButton.vue";
import AppSpinner from "@/components/AppSpinner.vue";
import EmptyState from "@/components/EmptyState.vue";
import InlineError from "@/components/InlineError.vue";
import PageHeader from "@/components/PageHeader.vue";
import Panel from "@/components/Panel.vue";
import ServiceTable from "@/components/ServiceTable.vue";
import StatusDot from "@/components/StatusDot.vue";
import { useServicesStore } from "@/stores/services";
import {
  auditActionKey,
  formatDate,
  gatewayHealthKey,
  gatewayHealthTone,
  prettifyCode,
} from "@/utils/format";

const { t, te, locale } = useI18n();
const store = useServicesStore();

const loading = ref(true);
const loadedOnce = ref(false);
const error = ref("");
const gateway = ref(null);
const audit = ref(null);

const services = computed(() => store.services);
const statuses = computed(() => store.statuses);
const activity = computed(() => audit.value?.items || []);
const routeCount = computed(() => gateway.value?.route_count ?? services.value.length);
const changeCount = computed(() => audit.value?.total ?? activity.value.length);

function actionLabel(action) {
  const key = auditActionKey(action);
  return te(key) ? t(key) : prettifyCode(action) || t("audit.actions.unknown");
}

function actorLabel(entry) {
  return entry.actor_email || entry.actor_sub || t("common.none");
}

function targetLabel(entry) {
  const type = entry.target_type;
  const id = entry.target_id;
  if (!type && !id) return t("common.none");
  if (!type) return String(id);
  if (!id) return String(type);
  if (type === "service") {
    if (/^\d+$/.test(String(id))) {
      const service = services.value.find((item) => String(item.id) === String(id));
      if (service) return `service: ${service.slug}`;
    }
    return `service: ${id}`;
  }
  if (type === "user" || type === "gateway") return `${type}: ${id}`;
  return `${type}:${id}`;
}

function resultLabel(result) {
  return result === "ok" ? t("status.succeeded") : t("status.failed");
}

async function load() {
  loading.value = true;
  error.value = "";
  const problems = [];

  try {
    await store.loadServices();
    await store.loadStatuses();
  } catch (err) {
    problems.push(normalizeError(err).message);
  }

  const [gatewayResult, auditResult] = await Promise.allSettled([
    getGatewayStatus(),
    listAudit({ limit: 6 }),
  ]);

  if (gatewayResult.status === "fulfilled") {
    gateway.value = gatewayResult.value;
  } else {
    gateway.value = null;
    problems.push(normalizeError(gatewayResult.reason).message);
  }

  if (auditResult.status === "fulfilled") {
    audit.value = auditResult.value;
  } else {
    audit.value = null;
    problems.push(normalizeError(auditResult.reason).message);
  }

  error.value = problems.filter(Boolean).join(" ");
  loadedOnce.value = true;
  loading.value = false;
}

onMounted(load);
</script>

<style scoped lang="scss">
.dashboardError {
  margin-bottom: 14px;
}

.dashboardLoading {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 140px;
}

.summary {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  margin-bottom: 16px;
  border: 1px solid var(--line);
  border-radius: var(--radius);
  background: var(--surface);
}

.summary__item {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
  padding: 13px 16px;

  & + & {
    border-left: 1px solid var(--line);
  }

  strong {
    font-size: 21px;
    font-weight: 500;
  }
}

.summary__label {
  color: var(--ink-3);
  font-size: 10.5px;
  font-weight: 500;
  letter-spacing: 0.06em;
  text-transform: uppercase;
}

.columns {
  display: grid;
  grid-template-columns: minmax(0, 1.4fr) minmax(0, 1fr);
  gap: 16px;
  margin-top: 16px;
}

.link {
  color: var(--accent);
  font-size: 12px;

  &:hover {
    text-decoration: underline;
  }
}

.activityHead {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 8px;
}

.activityHead__hint {
  color: var(--ink-3);
  font-size: 11.5px;
}

.activity {
  margin: 0;
  padding: 0;
  list-style: none;
}

.activity__item {
  display: flex;
  align-items: baseline;
  gap: 9px;
  padding: 8px 0;

  & + & {
    border-top: 1px solid var(--line);
  }
}

.activity__text {
  display: flex;
  flex: 1;
  flex-wrap: wrap;
  gap: 6px;
  min-width: 0;
  color: var(--ink);
  font-size: 12.5px;

  .mono {
    color: var(--ink-2);
    font-size: 11.5px;
  }
}

.activity__actor {
  overflow: hidden;
  color: var(--ink-3) !important;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.activity__time {
  color: var(--ink-3);
  font-size: 11px;
  white-space: nowrap;
}

.gatewayHint {
  margin-bottom: 10px;
  color: var(--ink-3);
  font-size: 11.5px;
}

.facts {
  display: flex;
  flex-direction: column;
  gap: 9px;
}

.facts__row {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 16px;

  dt {
    color: var(--ink-2);
    font-size: 12px;
  }

  dd {
    overflow: hidden;
    color: var(--ink);
    font-size: 11.5px;
    text-align: right;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
}

@media (max-width: 900px) {
  .summary {
    grid-template-columns: 1fr;
  }

  .summary__item + .summary__item {
    border-top: 1px solid var(--line);
    border-left: 0;
  }

  .columns {
    grid-template-columns: minmax(0, 1fr);
  }
}

@media (max-width: 600px) {
  .activity__item {
    flex-wrap: wrap;
  }

  .activity__text {
    order: 3;
    flex: 0 0 100%;
  }

  .activity__time {
    order: 2;
    margin-left: auto;
  }

  .activity__actor {
    flex: 0 0 100%;
  }
}
</style>
