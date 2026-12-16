import { ref } from "vue";
import { defineStore } from "pinia";

import { getConfig } from "@/api/config";
import { publicEndpointUrl } from "@/utils/endpoints";

export const useConfigStore = defineStore("config", () => {
  const publicGatewayUrl = ref("");
  const basePath = ref("/");
  const loaded = ref(false);
  let pending = null;

  function load(force = false) {
    if (loaded.value && !force) return Promise.resolve();
    if (pending) return pending;
    pending = getConfig()
      .then((data) => {
        publicGatewayUrl.value = data.public_gateway_url || "";
        basePath.value = data.base_path || "/";
        loaded.value = true;
      })
      .finally(() => {
        pending = null;
      });
    return pending;
  }

  function endpointUrl(prefix) {
    return publicEndpointUrl(publicGatewayUrl.value, prefix);
  }

  return { publicGatewayUrl, basePath, loaded, load, endpointUrl };
});
