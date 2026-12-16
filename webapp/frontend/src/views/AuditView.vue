<template>
  <PageHeader
    :eyebrow="t('audit.eyebrow')"
    :title="t('audit.title')"
    :description="t('audit.description')"
  />

  <Panel :title="t('audit.filtersTitle')">
    <form class="filters" @submit.prevent="applyFilters">
      <div class="filterField">
        <label class="filterField__label" for="audit-actor">{{ t("audit.filters.actor") }}</label>
        <input
          id="audit-actor"
          v-model="filters.actor"
          class="filterField__input"
          type="text"
          autocomplete="off"
          :placeholder="t('audit.filters.actorPlaceholder')"
        />
      </div>

      <div class="filterField filterField--select">
        <label class="filterField__label" for="audit-result">{{ t("audit.filters.result") }}</label>
        <select id="audit-result" v-model="filters.result" class="filterField__input">
          <option value="">{{ t("audit.filters.allResults") }}</option>
          <option value="ok">{{ t("audit.filters.ok") }}</option>
          <option value="error">{{ t("audit.filters.error") }}</option>
        </select>
      </div>

      <div class="filterField filterField--select">
        <label class="filterField__label" for="audit-service">{{ t("audit.filters.service") }}</label>
        <select id="audit-service" v-model="filters.service" class="filterField__input">
          <option value="">{{ t("audit.filters.allServices") }}</option>
          <option v-for="service in services" :key="service.id" :value="service.id">
            {{ service.name }} ({{ service.slug }})
          </option>
        </select>
      </div>

      <div class="filters__actions">
        <AppButton type="submit" variant="primary" :disabled="loading">
          {{ t("audit.apply") }}
        </AppButton>
        <AppButton :disabled="loading" @click="resetFilters">
          {{ t("audit.reset") }}
        </AppButton>
      </div>
    </form>

    <p v-if="servicesError" class="filters__hint">{{ servicesError }}</p>
  </Panel>

  <InlineError
    v-if="error"
    class="auditError"
    :title="t('audit.loadError')"
    :message="error"
    :retry-label="t('common.retry')"
    @retry="fetchAudit"
  />

  <Panel v-if="loading && !page" class="auditState">
    <AppSpinner :label="t('audit.loading')" />
  </Panel>

  <Panel v-else-if="page && !entries.length && !error" flush>
    <EmptyState :title="t('audit.empty')" :description="t('audit.emptyHint')" />
  </Panel>

  <Panel v-else-if="entries.length" flush>
    <div class="auditTable__wrap">
      <table class="auditTable">
        <thead>
          <tr>
            <th scope="col">{{ t("audit.columns.time") }}</th>
            <th scope="col">{{ t("audit.columns.actor") }}</th>
            <th scope="col">{{ t("audit.columns.action") }}</th>
            <th scope="col">{{ t("audit.columns.target") }}</th>
            <th scope="col">{{ t("audit.columns.result") }}</th>
            <th scope="col" class="auditTable__detailCol">
              <span class="srOnly">{{ t("audit.columns.details") }}</span>
            </th>
          </tr>
        </thead>
        <tbody>
          <template v-for="entry in entries" :key="entry.id">
            <tr
              class="auditRow"
              :class="{ 'is-open': expandedId === entry.id }"
              tabindex="0"
              :aria-expanded="expandedId === entry.id"
              @click="toggle(entry.id)"
              @keydown.enter.prevent="toggle(entry.id)"
              @keydown.space.prevent="toggle(entry.id)"
            >
              <td class="mono time">{{ formatDate(entry.created_at, locale) }}</td>
              <td class="mono actor">{{ actorLabel(entry) }}</td>
              <td>{{ actionLabel(entry.action) }}</td>
              <td class="mono target">{{ targetLabel(entry) }}</td>
              <td>
                <StatusDot
                  :tone="entry.result === 'ok' ? 'ok' : 'err'"
                  :label="resultLabel(entry.result)"
                />
              </td>
              <td class="auditTable__detailCol">
                <ChevronDown
                  class="chevron"
                  :size="14"
                  :stroke-width="1.8"
                  aria-hidden="true"
                />
              </td>
            </tr>
            <tr v-if="expandedId === entry.id" class="detailRow">
              <td colspan="6">
                <div class="detail">
                  <div v-if="entry.error" class="detail__block">
                    <span class="detail__label">{{ t("audit.errorDetail") }}</span>
                    <p class="detail__error">{{ entry.error }}</p>
                  </div>
                  <div class="detail__block">
                    <span class="detail__label">{{ t("audit.summary") }}</span>
                    <pre class="detail__summary mono">{{ summaryText(entry) }}</pre>
                  </div>
                </div>
              </td>
            </tr>
          </template>
        </tbody>
      </table>
    </div>

    <div class="pagination">
      <span class="pagination__summary mono">
        {{ t("audit.pageSummary", { from: rangeFrom, to: rangeTo, total: page.total }) }}
      </span>
      <div class="pagination__actions">
        <AppButton size="sm" :disabled="loading || offset === 0" @click="previous">
          {{ t("audit.previous") }}
        </AppButton>
        <AppButton size="sm" :disabled="loading || !hasNext" @click="next">
          {{ t("audit.next") }}
        </AppButton>
      </div>
    </div>
  </Panel>
</template>

<script setup>
import { ChevronDown } from "@lucide/vue";
import { computed, onMounted, reactive, ref } from "vue";
import { useI18n } from "vue-i18n";

import { listAudit } from "@/api/audit";
import { normalizeError } from "@/api/http";
import AppButton from "@/components/AppButton.vue";
import AppSpinner from "@/components/AppSpinner.vue";
import EmptyState from "@/components/EmptyState.vue";
import InlineError from "@/components/InlineError.vue";
import PageHeader from "@/components/PageHeader.vue";
import Panel from "@/components/Panel.vue";
import StatusDot from "@/components/StatusDot.vue";
import { useServicesStore } from "@/stores/services";
import { auditActionKey, formatDate, prettifyCode } from "@/utils/format";

const LIMIT = 50;

const { t, te, locale } = useI18n();
const servicesStore = useServicesStore();

const filters = reactive({ actor: "", result: "", service: "" });
const page = ref(null);
const offset = ref(0);
const loading = ref(true);
const error = ref("");
const servicesError = ref("");
const expandedId = ref(null);

let requestToken = 0;

const services = computed(() => servicesStore.services);
const entries = computed(() => page.value?.items || []);
const hasNext = computed(() => {
  if (!page.value) return false;
  return page.value.offset + page.value.items.length < page.value.total;
});
const appliedOffset = computed(() => page.value?.offset ?? offset.value);
const rangeFrom = computed(() => (entries.value.length ? appliedOffset.value + 1 : 0));
const rangeTo = computed(() => appliedOffset.value + entries.value.length);

function actionLabel(action) {
  const key = auditActionKey(action);
  return te(key) ? t(key) : prettifyCode(action) || t("audit.actions.unknown");
}

function resultLabel(result) {
  return result === "ok" ? t("status.succeeded") : t("status.failed");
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

function summaryText(entry) {
  const summary = entry.summary || {};
  if (!Object.keys(summary).length) return t("audit.noSummary");
  return JSON.stringify(summary, null, 2);
}

function toggle(id) {
  expandedId.value = expandedId.value === id ? null : id;
}

async function fetchAudit() {
  const token = ++requestToken;
  loading.value = true;
  error.value = "";
  try {
    const result = await listAudit({
      actor: filters.actor.trim() || undefined,
      result: filters.result || undefined,
      service: filters.service || undefined,
      limit: LIMIT,
      offset: offset.value,
    });
    if (token !== requestToken) return;
    page.value = result;
  } catch (err) {
    if (token !== requestToken) return;
    error.value = normalizeError(err).message;
  } finally {
    if (token === requestToken) loading.value = false;
  }
}

function applyFilters() {
  offset.value = 0;
  expandedId.value = null;
  fetchAudit();
}

function resetFilters() {
  filters.actor = "";
  filters.result = "";
  filters.service = "";
  offset.value = 0;
  expandedId.value = null;
  fetchAudit();
}

function previous() {
  offset.value = Math.max(0, offset.value - LIMIT);
  expandedId.value = null;
  fetchAudit();
}

function next() {
  if (!hasNext.value) return;
  offset.value += LIMIT;
  expandedId.value = null;
  fetchAudit();
}

async function loadServices() {
  servicesError.value = "";
  try {
    await servicesStore.loadServices();
  } catch {
    servicesError.value = t("audit.servicesError");
  }
}

onMounted(() => {
  fetchAudit();
  loadServices();
});
</script>

<style scoped lang="scss">
.filters {
  display: flex;
  align-items: flex-end;
  flex-wrap: wrap;
  gap: 10px;
}

.filterField {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 4px;
  min-width: 180px;
}

.filterField--select {
  flex: 0 1 180px;
}

.filterField__label {
  color: var(--ink-2);
  font-size: 11.5px;
  font-weight: 500;
}

.filterField__input {
  width: 100%;
  min-width: 0;
  padding: 6px 8px;
  border: 1px solid var(--line-strong);
  border-radius: var(--radius);
  background: var(--surface);
  color: var(--ink);
  font-size: 12.5px;

  &:focus {
    border-color: var(--accent);
    outline: none;
  }
}

.filters__actions {
  display: flex;
  gap: 8px;
}

.filters__hint {
  margin-top: 10px;
  color: var(--warn);
  font-size: 11.5px;
}

.auditError {
  margin-top: 14px;
}

.auditState {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 120px;
  margin-top: 14px;
}

.auditTable__wrap {
  position: relative;
  overflow-x: auto;
  overflow-x: overlay;
  overflow-y: hidden;
  overscroll-behavior-x: contain;
}

.auditTable {
  width: 100%;
  min-width: 760px;

  th {
    padding: 8px 16px;
    border-bottom: 1px solid var(--line);
    color: var(--ink-3);
    font-size: 10.5px;
    font-weight: 500;
    letter-spacing: 0.06em;
    text-align: left;
    text-transform: uppercase;
    white-space: nowrap;
  }

  td {
    padding: 9px 16px;
    border-bottom: 1px solid var(--line);
    font-size: 12px;
    vertical-align: middle;
  }
}

.auditRow {
  cursor: pointer;

  &:hover {
    background: var(--row-hover);
  }

  &.is-open {
    background: var(--row-hover);

    .chevron {
      transform: rotate(180deg);
    }
  }
}

.time {
  color: var(--ink-2);
  font-size: 11.5px;
  white-space: nowrap;
}

.actor {
  max-width: 220px;
  overflow: hidden;
  color: var(--ink-2);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.target {
  max-width: 260px;
  overflow: hidden;
  color: var(--ink-2);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.auditTable__detailCol {
  width: 1%;
  text-align: right;
}

.chevron {
  color: var(--ink-3);
  transition: transform 0.12s ease;
}

.detailRow td {
  padding: 0;
  border-bottom: 1px solid var(--line);
  background: var(--surface-2);
}

.detail {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 12px 16px;
}

.detail__label {
  display: block;
  margin-bottom: 4px;
  color: var(--ink-3);
  font-size: 10.5px;
  font-weight: 500;
  letter-spacing: 0.06em;
  text-transform: uppercase;
}

.detail__error {
  color: var(--err);
  font-size: 12px;
  overflow-wrap: anywhere;
}

.detail__summary {
  margin: 0;
  max-height: 320px;
  overflow: auto;
  overflow: overlay;
  overscroll-behavior: contain;
  color: var(--ink-2);
  font-size: 11px;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.pagination {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 16px;
  border-top: 1px solid var(--line);
}

.pagination__summary {
  color: var(--ink-3);
  font-size: 11px;
}

.pagination__actions {
  display: flex;
  gap: 8px;
}

.srOnly {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip: rect(0 0 0 0);
  white-space: nowrap;
}

@media (max-width: 680px) {
  .filterField,
  .filterField--select {
    flex-basis: 100%;
  }

  .pagination {
    align-items: flex-start;
    flex-direction: column;
  }
}
</style>
