import { ref } from "vue";
import { defineStore } from "pinia";

import { normalizeError } from "@/api/http";
import * as servicesApi from "@/api/services";
import * as gatewayApi from "@/api/gateway";

const ROUTES_DIRTY_KEY = "vindegis-routes-dirty";

function sortServices(list) {
  return [...list].sort((left, right) => String(left.slug).localeCompare(String(right.slug)));
}

function isManagedService(service) {
  if (!service) return false;
  return service.managed ?? Boolean(service.image);
}

function readRoutesDirty() {
  try {
    return sessionStorage.getItem(ROUTES_DIRTY_KEY) === "1";
  } catch {
    return false;
  }
}

export const useServicesStore = defineStore("services", () => {
  const services = ref([]);
  const detail = ref(null);
  const statuses = ref({});
  const logs = ref({});
  const loading = ref(false);
  const error = ref("");
  const routesDirty = ref(readRoutesDirty());
  const gatewayHealth = ref("unknown");

  function markRoutesDirty() {
    routesDirty.value = true;
    try {
      sessionStorage.setItem(ROUTES_DIRTY_KEY, "1");
    } catch {}
  }

  function clearRoutesDirty() {
    routesDirty.value = false;
    try {
      sessionStorage.removeItem(ROUTES_DIRTY_KEY);
    } catch {}
  }

  async function run(task) {
    loading.value = true;
    error.value = "";
    try {
      return await task();
    } catch (err) {
      error.value = normalizeError(err).message;
      throw err;
    } finally {
      loading.value = false;
    }
  }

  function dropRuntime(id) {
    const nextStatuses = { ...statuses.value };
    const nextLogs = { ...logs.value };
    delete nextStatuses[id];
    delete nextLogs[id];
    statuses.value = nextStatuses;
    logs.value = nextLogs;
  }

  function findService(id) {
    if (detail.value?.id === id) return detail.value;
    return services.value.find((item) => item.id === id) || null;
  }

  function pruneRuntime(list) {
    const nextStatuses = { ...statuses.value };
    const nextLogs = { ...logs.value };
    let changed = false;
    for (const service of list) {
      if (isManagedService(service)) continue;
      if (Object.prototype.hasOwnProperty.call(nextStatuses, service.id)) {
        delete nextStatuses[service.id];
        changed = true;
      }
      if (Object.prototype.hasOwnProperty.call(nextLogs, service.id)) {
        delete nextLogs[service.id];
        changed = true;
      }
    }
    if (!changed) return;
    statuses.value = nextStatuses;
    logs.value = nextLogs;
  }

  function replaceInList(service) {
    if (!service?.id) return;
    services.value = sortServices([
      ...services.value.filter((item) => item.id !== service.id),
      service,
    ]);
    if (!isManagedService(service)) dropRuntime(service.id);
  }

  function setDetail(service) {
    if (!service) return;
    detail.value = service;
    replaceInList(service);
  }

  async function loadServices() {
    return run(async () => {
      services.value = sortServices(await servicesApi.listServices());
      pruneRuntime(services.value);
      return services.value;
    });
  }

  async function loadDetail(id) {
    return run(async () => {
      const service = await servicesApi.getService(id);
      detail.value = service;
      replaceInList(service);
      return service;
    });
  }

  async function loadStatus(id) {
    const service = findService(id);
    if (service && !isManagedService(service)) {
      dropRuntime(id);
      return null;
    }

    return run(async () => {
      const status = await servicesApi.getServiceStatus(id);
      statuses.value = { ...statuses.value, [id]: status };
      return status;
    });
  }

  async function loadStatuses(ids) {
    return run(async () => {
      let list = services.value;
      if (!list.length) {
        list = sortServices(await servicesApi.listServices());
        services.value = list;
      }
      pruneRuntime(list);

      const byId = new Map(list.map((item) => [item.id, item]));
      const requested = Array.isArray(ids) && ids.length ? ids : list.map((item) => item.id);
      for (const id of requested) {
        const service = byId.get(id) || findService(id);
        if (service && !isManagedService(service)) dropRuntime(id);
      }

      const targets = requested.filter((id) => {
        const service = byId.get(id) || findService(id);
        return !service || isManagedService(service);
      });

      const results = await Promise.all(
        targets.map((id) => servicesApi.getServiceStatus(id).then((status) => [id, status])),
      );
      const next = { ...statuses.value };
      for (const [id, status] of results) next[id] = status;
      statuses.value = next;
      return next;
    });
  }

  async function create(payload) {
    return run(async () => {
      const service = await servicesApi.createService(payload);
      detail.value = service;
      replaceInList(service);
      markRoutesDirty();
      return service;
    });
  }

  async function update(id, payload) {
    return run(async () => {
      const service = await servicesApi.updateService(id, payload);
      detail.value = service;
      replaceInList(service);
      markRoutesDirty();
      return service;
    });
  }

  async function remove(id, version) {
    return run(async () => {
      await servicesApi.deleteService(id, version);
      services.value = services.value.filter((item) => item.id !== id);
      if (detail.value?.id === id) detail.value = null;
      const nextStatuses = { ...statuses.value };
      const nextLogs = { ...logs.value };
      delete nextStatuses[id];
      delete nextLogs[id];
      statuses.value = nextStatuses;
      logs.value = nextLogs;
      clearRoutesDirty();
      return true;
    });
  }

  async function replaceEnv(id, vars) {
    return run(async () => {
      const service = await servicesApi.replaceEnv(id, vars);
      detail.value = service;
      replaceInList(service);
      return service;
    });
  }

  async function applyStackEnv(id) {
    return run(() => servicesApi.applyStackEnv(id));
  }

  function statusFromAction(id, result) {
    const previous = statuses.value[id] || {};
    statuses.value = {
      ...statuses.value,
      [id]: {
        ...previous,
        service_id: id,
        project: result.project,
        state: result.state,
        containers: result.containers || [],
      },
    };
  }

  async function deploy(id) {
    return run(async () => {
      const result = await servicesApi.deployService(id);
      statusFromAction(id, result);
      return result;
    });
  }

  async function start(id) {
    return run(async () => {
      const result = await servicesApi.startService(id);
      statusFromAction(id, result);
      return result;
    });
  }

  async function stop(id) {
    return run(async () => {
      const result = await servicesApi.stopService(id);
      statusFromAction(id, result);
      return result;
    });
  }

  async function restart(id) {
    return run(async () => {
      const result = await servicesApi.restartService(id);
      statusFromAction(id, result);
      return result;
    });
  }

  async function loadLogs(id, tail = 200) {
    return run(async () => {
      const result = await servicesApi.getServiceLogs(id, tail);
      logs.value = { ...logs.value, [id]: result.output };
      return result.output;
    });
  }

  async function applyGateway() {
    const result = await run(() => gatewayApi.applyGateway());
    if (result?.health) gatewayHealth.value = result.health;
    if (result?.applied && !result?.rolled_back) clearRoutesDirty();
    return result;
  }

  async function validateGateway() {
    return run(() => gatewayApi.validateGateway());
  }

  async function loadGatewayHealth() {
    try {
      const status = await gatewayApi.getGatewayStatus();
      gatewayHealth.value = status?.health || "unknown";
    } catch {
      gatewayHealth.value = "error";
    }
  }

  return {
    services,
    detail,
    statuses,
    logs,
    loading,
    error,
    routesDirty,
    gatewayHealth,
    markRoutesDirty,
    clearRoutesDirty,
    loadServices,
    loadDetail,
    loadStatus,
    loadStatuses,
    create,
    update,
    remove,
    replaceEnv,
    applyStackEnv,
    deploy,
    start,
    stop,
    restart,
    loadLogs,
    applyGateway,
    validateGateway,
    loadGatewayHealth,
  };
});
