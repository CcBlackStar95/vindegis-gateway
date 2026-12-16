<template>
  <div class="serviceTable__wrap" data-tour="service-table">
    <table class="serviceTable">
      <thead>
        <tr>
          <th scope="col">{{ t("services.columns.name") }}</th>
          <th scope="col">{{ t("services.columns.route") }}</th>
          <th scope="col">{{ t("services.columns.image") }}</th>
          <th scope="col">{{ t("services.columns.status") }}</th>
          <th scope="col">{{ t("services.columns.updated") }}</th>
          <th scope="col" class="serviceTable__actionCol">
            <span class="srOnly">{{ t("services.columns.open") }}</span>
          </th>
        </tr>
      </thead>
      <tbody>
        <tr
          v-for="service in services"
          :key="service.id"
          class="serviceTable__row"
          tabindex="0"
          @click="openService(service)"
          @keydown.enter.prevent="openService(service)"
          @keydown.space.prevent="openService(service)"
        >
          <td>
            <span class="serviceTable__name">
              <span class="serviceTable__nameLine">
                {{ service.name }}
                <span
                  class="serviceTable__mode"
                  :class="isManaged(service) ? 'serviceTable__mode--managed' : 'serviceTable__mode--unmanaged'"
                >
                  {{ isManaged(service) ? t("services.managed") : t("services.unmanaged") }}
                </span>
              </span>
              <span class="mono">{{ service.slug }}</span>
            </span>
          </td>
          <td>
            <span class="mono">{{ defaultPrefix(service) || t("common.none") }}</span>
            <span class="serviceTable__kind">{{ kindLabel(defaultKind(service)) }}</span>
            <span v-if="extraEndpoints(service).length" class="serviceTable__endpointCount">
              {{ t("services.endpointCount", { count: serviceEndpoints(service).length }) }}
            </span>
            <span
              v-if="secondaryPrefixes(service)"
              class="serviceTable__secondary mono"
              :title="secondaryPrefixes(service)"
            >
              {{ secondaryPrefixes(service) }}
            </span>
          </td>
          <td
            class="serviceTable__image mono"
            :title="service.image || t('services.noContainer')"
          >
            {{ service.image || t("services.noContainer") }}
          </td>
          <td>
            <StatusDot
              v-if="isManaged(service)"
              :tone="statusTone(stateFor(service))"
              :label="t(statusKey(stateFor(service)))"
            />
            <span v-else class="serviceTable__routeOnly">{{ t("services.routeOnly") }}</span>
          </td>
          <td class="serviceTable__time">{{ formatDate(service.updated_at, locale) }}</td>
          <td class="serviceTable__actionCol">
            <a
              v-if="openUrl(service)"
              class="serviceTable__open"
              :href="openUrl(service)"
              target="_blank"
              rel="noopener noreferrer"
              :title="t('services.openRouteHint')"
              :aria-label="t('services.openRouteAria', { name: service.name })"
              @click.stop
            >
              <ExternalLink :size="13" :stroke-width="1.8" aria-hidden="true" />
              {{ t("services.openRoute") }}
            </a>
          </td>
        </tr>
      </tbody>
    </table>
  </div>
</template>

<script setup>
import { ExternalLink } from "@lucide/vue";
import { useI18n } from "vue-i18n";
import { useRouter } from "vue-router";

import StatusDot from "@/components/StatusDot.vue";
import { useConfigStore } from "@/stores/config";
import {
  defaultServiceEndpoint,
  openableServiceEndpoint,
  secondaryServiceEndpoints,
  serviceEndpoints,
} from "@/utils/endpoints";
import { formatDate, statusKey, statusTone } from "@/utils/format";

const props = defineProps({
  services: { type: Array, required: true },
  statuses: { type: Object, default: () => ({}) },
});

const { t, locale } = useI18n();
const router = useRouter();
const config = useConfigStore();

function openService(service) {
  router.push(`/services/${service.slug}`);
}

function openUrl(service) {
  const endpoint = openableServiceEndpoint(service);
  if (!endpoint) return "";
  return config.endpointUrl(endpoint.prefix);
}

function isManaged(service) {
  if (!service) return false;
  return service.managed ?? Boolean(service.image);
}

const KIND_KEYS = {
  http: "services.kindHttp",
  ws: "services.kindWs",
  s3: "services.kindS3",
  tcp: "services.kindTcp",
};

function kindLabel(kind) {
  return t(KIND_KEYS[kind] || "services.kindHttp");
}

function defaultPrefix(service) {
  return defaultServiceEndpoint(service)?.prefix || "";
}

function defaultKind(service) {
  return defaultServiceEndpoint(service)?.kind;
}

function extraEndpoints(service) {
  return secondaryServiceEndpoints(service);
}

function secondaryPrefixes(service) {
  return secondaryServiceEndpoints(service)
    .map((endpoint) => endpoint.prefix)
    .filter(Boolean)
    .join(", ");
}

function stateFor(service) {
  return props.statuses[service.id]?.state || (service.enabled ? "unknown" : "stopped");
}
</script>

<style scoped lang="scss">
.serviceTable__wrap {
  overflow-x: auto;
  overflow-x: overlay;
  overflow-y: hidden;
  overscroll-behavior-x: contain;
}

.serviceTable {
  width: 100%;
  min-width: 720px;
}

.serviceTable th {
  padding: 8px 12px;
  border-bottom: 1px solid var(--line);
  color: var(--ink-3);
  font-size: 10.5px;
  font-weight: 500;
  letter-spacing: 0.06em;
  text-align: left;
  text-transform: uppercase;
  white-space: nowrap;
}

.serviceTable td {
  padding: 10px 12px;
  border-bottom: 1px solid var(--line);
  vertical-align: middle;
}

.serviceTable tbody tr:last-child td {
  border-bottom: 0;
}

.serviceTable__row {
  cursor: pointer;

  &:hover {
    background: var(--row-hover);

    .serviceTable__name {
      color: var(--accent);
    }
  }

  &:focus-visible {
    outline: 2px solid var(--accent);
    outline-offset: -2px;
  }
}

.serviceTable__name {
  display: inline-flex;
  flex-direction: column;
  color: var(--ink);
  font-size: 13px;
  font-weight: 500;
  line-height: 1.25;

  .mono {
    margin-top: 2px;
    color: var(--ink-3);
    font-size: 11px;
    font-weight: 400;
  }
}

.serviceTable__nameLine {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}

.serviceTable__mode {
  padding: 0 5px;
  border: 1px solid var(--line-strong);
  border-radius: 2px;
  color: var(--ink-3);
  font-size: 9.5px;
  font-weight: 500;
  letter-spacing: 0.05em;
  text-transform: uppercase;
  white-space: nowrap;
}

.serviceTable__mode--managed {
  border-color: var(--accent);
  color: var(--accent);
}

.serviceTable__routeOnly {
  color: var(--ink-3);
  font-size: 11.5px;
  white-space: nowrap;
}

.serviceTable__kind {
  margin-left: 7px;
  color: var(--ink-3);
  font-size: 10.5px;
  letter-spacing: 0.04em;
  text-transform: uppercase;
}

.serviceTable__endpointCount {
  margin-left: 7px;
  color: var(--ink-3);
  font-size: 10.5px;
  white-space: nowrap;
}

.serviceTable__secondary {
  display: block;
  max-width: 260px;
  margin-top: 2px;
  overflow: hidden;
  color: var(--ink-3);
  font-size: 10.5px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.serviceTable__image {
  max-width: 260px;
  overflow: hidden;
  color: var(--ink-2);
  font-size: 11.5px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.serviceTable__time {
  color: var(--ink-2);
  font-size: 12px;
  white-space: nowrap;
}

.serviceTable__actionCol {
  width: 1%;
  white-space: nowrap;
}

.srOnly {
  position: absolute;
  width: 1px;
  height: 1px;
  margin: -1px;
  padding: 0;
  overflow: hidden;
  clip: rect(0, 0, 0, 0);
  white-space: nowrap;
  border: 0;
}

.serviceTable__open {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  color: var(--accent);
  font-size: 11.5px;
  font-weight: 500;
  text-decoration: none;

  &:hover {
    color: var(--accent-hover);
    text-decoration: underline;
  }
}
</style>
