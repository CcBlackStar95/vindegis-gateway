<template>
  <AppDialog
    v-model="open"
    :title="isEdit ? t('service.form.editTitle', { name: service?.name || '' }) : t('service.form.createTitle')"
    :close-label="t('common.close')"
    size="wide"
  >
    <form v-if="open" :id="formId" class="serviceForm" novalidate @submit.prevent="submit">
      <div v-if="!isEdit && !guideOpen" class="serviceForm__guidePrompt">
        <div class="serviceForm__guideCopy">
          <p class="serviceForm__guideTitle">{{ t("service.form.guide.promptTitle") }}</p>
          <p class="serviceForm__guideBody">{{ t("service.form.guide.promptBody") }}</p>
        </div>
        <AppButton variant="secondary" size="sm" type="button" @click="guideOpen = true">
          <CircleHelp :size="14" :stroke-width="1.8" aria-hidden="true" />
          {{ t("service.form.guide.start") }}
        </AppButton>
      </div>

      <ServiceFormGuide
        v-if="!isEdit"
        v-model:open="guideOpen"
        :kind="form.endpoints[0]?.kind || 'http'"
      />

      <div v-if="!isEdit" class="serviceForm__presets">
        <div class="serviceForm__presetHeader">
          <p class="serviceForm__presetTitle">{{ t("service.form.presets.title") }}</p>
          <span class="field__hint">{{ t("service.form.presets.hint") }}</span>
        </div>
        <PresetSelect
          :presets="presets"
          :model-value="selectedPresetId"
          :managed="form.managed"
          :loading="presetsLoading"
          :error="presetsError"
          @update:model-value="selectPreset"
        />
        <p class="field__hint">{{ t("service.form.presets.credentialsHint") }}</p>
      </div>

      <InlineError
        v-if="serverError"
        class="serviceForm__serverError"
        :title="t('service.form.serverError')"
        :message="serverErrorMessage"
      />

      <InlineError
        v-if="applyError"
        class="serviceForm__serverError"
        :title="t('service.form.containerApplyError')"
        :message="applyError"
      />

      <div v-if="applyOutput" class="serviceForm__applyOutput">
        <p class="field__hint">{{ t("service.form.containerOutput") }}</p>
        <pre class="serviceForm__output">{{ applyOutput }}</pre>
      </div>

      <section class="serviceForm__section" aria-labelledby="sf-section-general">
        <header class="serviceForm__sectionHead">
          <span class="serviceForm__sectionIndex" aria-hidden="true">01</span>
          <div class="serviceForm__sectionCopy">
            <h3 id="sf-section-general" class="serviceForm__sectionTitle">
              {{ t("service.form.general") }}
            </h3>
            <p class="serviceForm__sectionHint">{{ t("service.form.generalHint") }}</p>
          </div>
        </header>
        <fieldset class="serviceForm__group">
          <div class="serviceForm__grid">
          <div v-if="!isEdit" class="field">
            <FieldLabel
              html-for="sf-slug"
              :text="t('service.form.slug')"
              :field="t('service.form.slug')"
              :help="t('service.form.help.slug')"
            />
            <input
              id="sf-slug"
              v-model="form.slug"
              class="field__input mono"
              data-form-tour="slug"
              type="text"
              maxlength="40"
              autocomplete="off"
              autocapitalize="none"
              spellcheck="false"
              autofocus
              :aria-invalid="Boolean(errors.slug)"
              :aria-describedby="errors.slug ? 'sf-slug-error sf-slug-hint' : 'sf-slug-hint'"
            />
            <p id="sf-slug-hint" class="field__hint">{{ t("service.form.slugHint") }}</p>
            <p v-if="errors.slug" id="sf-slug-error" class="field__error" role="alert">
              {{ errors.slug }}
            </p>
          </div>

          <div class="field">
            <FieldLabel
              html-for="sf-name"
              :text="t('service.form.name')"
              :field="t('service.form.name')"
              :help="t('service.form.help.name')"
            />
            <input
              id="sf-name"
              v-model="form.name"
              class="field__input"
              type="text"
              maxlength="120"
              :autofocus="isEdit"
              :aria-invalid="Boolean(errors.name)"
              :aria-describedby="errors.name ? 'sf-name-error' : undefined"
            />
            <p v-if="errors.name" id="sf-name-error" class="field__error" role="alert">
              {{ errors.name }}
            </p>
          </div>

          <div class="field field--wide">
            <FieldLabel
              html-for="sf-description"
              :text="t('service.form.description')"
              :field="t('service.form.description')"
              :help="t('service.form.help.description')"
            />
            <textarea
              id="sf-description"
              v-model="form.description"
              class="field__input"
              rows="2"
              maxlength="2000"
            />
          </div>

          <div class="check field--wide">
            <input id="sf-managed" v-model="form.managed" type="checkbox" />
            <label for="sf-managed">{{ t("service.form.managed") }}</label>
            <FieldHelp
              :field="t('service.form.managed')"
              :help="t('service.form.help.managed')"
            />
          </div>

          <p v-if="!form.managed" class="field__hint field--wide">
            {{ t("service.form.unmanagedHint") }}
          </p>

          <div class="check field--wide">
            <input id="sf-enabled" v-model="form.enabled" type="checkbox" />
            <label for="sf-enabled">{{ t("service.form.enabled") }}</label>
            <FieldHelp
              :field="t('service.form.enabled')"
              :help="t('service.form.help.enabled')"
            />
          </div>
        </div>
        </fieldset>
      </section>

      <section
        v-if="form.managed"
        class="serviceForm__section"
        aria-labelledby="sf-section-container"
      >
        <header class="serviceForm__sectionHead">
          <span class="serviceForm__sectionIndex" aria-hidden="true">02</span>
          <div class="serviceForm__sectionCopy">
            <h3 id="sf-section-container" class="serviceForm__sectionTitle">
              {{ t("service.form.container") }}
            </h3>
            <p class="serviceForm__sectionHint">{{ t("service.form.containerHint") }}</p>
          </div>
        </header>
        <fieldset class="serviceForm__group">
          <div class="serviceForm__grid">
          <div class="field field--wide">
            <FieldLabel
              html-for="sf-image"
              :text="t('service.form.image')"
              :field="t('service.form.image')"
              :help="t('service.form.help.image')"
            />
            <input
              id="sf-image"
              v-model="form.image"
              class="field__input mono"
              data-form-tour="image"
              type="text"
              maxlength="512"
              autocomplete="off"
              spellcheck="false"
              :aria-invalid="Boolean(errors.image)"
              :aria-describedby="errors.image ? 'sf-image-error' : undefined"
            />
            <p v-if="errors.image" id="sf-image-error" class="field__error" role="alert">
              {{ errors.image }}
            </p>
          </div>

          <div class="field">
            <FieldLabel
              html-for="sf-restart"
              :text="t('service.form.restartPolicy')"
              :field="t('service.form.restartPolicy')"
              :help="t('service.form.help.restartPolicy')"
            />
            <input
              id="sf-restart"
              v-model="form.restart_policy"
              class="field__input mono"
              type="text"
              maxlength="40"
              spellcheck="false"
              :aria-invalid="Boolean(errors.restart_policy)"
              :aria-describedby="
                errors.restart_policy ? 'sf-restart-error sf-restart-hint' : 'sf-restart-hint'
              "
            />
            <p id="sf-restart-hint" class="field__hint">{{ t("service.form.restartHint") }}</p>
            <p v-if="errors.restart_policy" id="sf-restart-error" class="field__error" role="alert">
              {{ errors.restart_policy }}
            </p>
          </div>

          <details
            class="serviceForm__advanced field--wide"
            :open="advancedOpen"
            @toggle="advancedOpen = $event.target.open"
          >
            <summary class="serviceForm__advancedSummary">
              <span class="serviceForm__advancedTitle">
                {{ t("service.form.advancedContainer") }}
              </span>
              <span class="field__hint">{{ t("service.form.advancedContainerHint") }}</span>
              <ChevronDown
                class="serviceForm__advancedIcon"
                :size="16"
                :stroke-width="1.8"
                aria-hidden="true"
              />
            </summary>
            <div class="serviceForm__grid serviceForm__grid--advanced">
          <div class="field field--wide">
            <FieldLabel
              html-for="sf-volumes"
              :text="t('service.form.volumes')"
              :field="t('service.form.volumes')"
              :help="t('service.form.help.volumes')"
            />
            <textarea
              id="sf-volumes"
              v-model="form.volumes"
              class="field__input mono"
              rows="3"
              spellcheck="false"
              :aria-invalid="Boolean(errors.volumes)"
              :aria-describedby="errors.volumes ? 'sf-volumes-error sf-volumes-hint' : 'sf-volumes-hint'"
            />
            <p id="sf-volumes-hint" class="field__hint">{{ t("service.form.volumesHint") }}</p>
            <p v-if="errors.volumes" id="sf-volumes-error" class="field__error" role="alert">
              {{ errors.volumes }}
            </p>
          </div>

          <div class="field">
            <FieldLabel
              html-for="sf-command"
              :text="t('service.form.command')"
              :field="t('service.form.command')"
              :help="t('service.form.help.command')"
            />
            <input
              id="sf-command"
              v-model="form.command"
              class="field__input mono"
              type="text"
              maxlength="2000"
              spellcheck="false"
            />
          </div>

          <div class="field">
            <FieldLabel
              html-for="sf-healthcheck"
              :text="t('service.form.healthcheck')"
              :field="t('service.form.healthcheck')"
              :help="t('service.form.help.healthcheck')"
            />
            <input
              id="sf-healthcheck"
              v-model="form.healthcheck"
              class="field__input mono"
              type="text"
              maxlength="2000"
              spellcheck="false"
            />
          </div>

          <div class="field field--wide">
            <FieldLabel
              html-for="sf-advanced"
              :text="t('service.form.advancedYaml')"
              :field="t('service.form.advancedYaml')"
              :help="t('service.form.help.advancedYaml')"
            />
            <textarea
              id="sf-advanced"
              v-model="form.advanced_yaml"
              class="field__input mono"
              rows="5"
              spellcheck="false"
            />
            <p class="field__hint">{{ t("service.form.advancedYamlHint") }}</p>
            <div v-if="isEdit" class="serviceForm__managedEnv">
              <p class="field__hint">
                <strong>{{ t("service.form.managedEnvTitle") }}</strong>
                <span v-if="managedEnvKeys.length" class="mono">
                  {{ managedEnvKeys.join(", ") }}
                </span>
                <span v-else>{{ t("service.form.managedEnvNone") }}</span>
              </p>
            </div>
            <p class="field__hint">{{ t("service.form.advancedYamlEnvHint") }}</p>
          </div>
            </div>
          </details>
        </div>
        </fieldset>
      </section>

      <section class="serviceForm__section" aria-labelledby="sf-section-endpoints">
        <header class="serviceForm__sectionHead">
          <span class="serviceForm__sectionIndex" aria-hidden="true">
            {{ form.managed ? "03" : "02" }}
          </span>
          <div class="serviceForm__sectionCopy">
            <h3 id="sf-section-endpoints" class="serviceForm__sectionTitle">
              {{ t("service.form.endpoints") }}
            </h3>
            <p class="serviceForm__sectionHint">{{ t("service.form.endpointsHint") }}</p>
          </div>
        </header>
        <fieldset class="serviceForm__group">
        <p v-if="errors.endpoints" class="field__error" role="alert">
          {{ errors.endpoints }}
        </p>

        <div
          v-for="(endpoint, index) in form.endpoints"
          :key="endpoint.key"
          class="endpointCard"
        >
          <div class="endpointCard__head">
            <div class="endpointCard__title">
              <span class="endpointCard__name mono">
                {{
                  index === 0
                    ? t("service.form.defaultEndpoint")
                    : endpoint.name || t("service.form.endpointName")
                }}
              </span>
              <span class="endpointCard__badge">
                {{ index === 0 ? t("service.form.endpointDefaultBadge") : t("service.form.endpointExtraBadge") }}
              </span>
            </div>
            <AppButton
              v-if="index > 0"
              variant="ghost"
              size="sm"
              type="button"
              :aria-label="t('service.form.removeEndpointAria', { name: endpoint.name || index + 1 })"
              @click="removeEndpoint(index)"
            >
              <Trash2 :size="13" :stroke-width="1.8" aria-hidden="true" />
              {{ t("service.form.removeEndpoint") }}
            </AppButton>
          </div>

          <EndpointFields
            :endpoint="endpoint"
            :index="index"
            :errors="errors"
            :is-default="index === 0"
            :service-slug="form.slug"
            :managed="form.managed"
            @prefix-input="onEndpointPrefixInput(endpoint)"
            @name-input="onEndpointNameInput(endpoint)"
          />
        </div>

        <div class="serviceForm__endpointActions">
          <AppButton variant="secondary" size="sm" type="button" @click="addEndpoint">
            <Plus :size="14" :stroke-width="1.8" aria-hidden="true" />
            {{ t("service.form.addEndpoint") }}
          </AppButton>
        </div>

        <p v-if="serviceRoles.length" class="field__hint">
          {{ t("service.form.serviceRolesHint", { roles: serviceRoles.join(", ") }) }}
        </p>
        </fieldset>
      </section>
    </form>

    <template #footer>
      <AppButton variant="ghost" type="button" @click="close">
        {{ t("service.form.cancel") }}
      </AppButton>
      <AppButton
        variant="primary"
        type="submit"
        :form="formId"
        :disabled="saving"
        data-form-tour="save"
      >
        {{
          applying
            ? t("service.form.applyingContainer")
            : saving
              ? t("service.form.saving")
              : t("service.form.save")
        }}
      </AppButton>
    </template>
  </AppDialog>
</template>

<script setup>
import { ChevronDown, CircleHelp, Plus, Trash2 } from "@lucide/vue";
import { computed, ref, watch } from "vue";
import { useI18n } from "vue-i18n";

import { normalizeError } from "@/api/http";
import { listPresets } from "@/api/services";
import AppButton from "@/components/AppButton.vue";
import AppDialog from "@/components/AppDialog.vue";
import EndpointFields from "@/components/EndpointFields.vue";
import FieldHelp from "@/components/FieldHelp.vue";
import FieldLabel from "@/components/FieldLabel.vue";
import InlineError from "@/components/InlineError.vue";
import PresetSelect from "@/components/PresetSelect.vue";
import ServiceFormGuide from "@/components/ServiceFormGuide.vue";
import { useServicesStore } from "@/stores/services";
import { useUiStore } from "@/stores/ui";
import { optionalInteger } from "@/utils/endpoints";

const DEFAULT_ENDPOINT_NAME = "default";
const ENDPOINT_NAME_RE = /^[a-z0-9][a-z0-9-]{0,31}$/;
const TUNNEL_NAME_RE = /^[a-z0-9][a-z0-9-]{0,62}$/;
const HOST_TARGET_ALIASES = new Set([
  "host.docker.internal",
  "gateway.docker.internal",
  "host.containers.internal",
  "docker.for.mac.host.internal",
  "kubernetes.docker.internal",
]);
const PREFIX_RE = /^\/[A-Za-z0-9._~-]+(?:\/[A-Za-z0-9._~-]+)*$/;

const open = defineModel("open", { type: Boolean, default: false });

const props = defineProps({
  service: { type: Object, default: null },
});

const emit = defineEmits(["saved"]);

const { t } = useI18n();
const store = useServicesStore();
const ui = useUiStore();

const formId = "service-form";
let endpointSequence = 0;
const form = ref(blankForm());
const errors = ref({});
const serverError = ref(null);
const saving = ref(false);
const applying = ref(false);
const applyOutput = ref("");
const applyError = ref("");
const baseline = ref(null);
const guideOpen = ref(false);
const presets = ref([]);
const presetsLoading = ref(false);
const presetsError = ref("");
const selectedPresetId = ref("");
const advancedOpen = ref(false);
const ADVANCED_CONTAINER_FIELDS = ["volumes", "command", "healthcheck", "advanced_yaml"];

function hasAdvancedContainerValues(value) {
  return ADVANCED_CONTAINER_FIELDS.some((field) =>
    String(value?.[field] || "").trim(),
  );
}

function openAdvancedForFields(value) {
  if (ADVANCED_CONTAINER_FIELDS.some((field) => Boolean(value?.[field]))) {
    advancedOpen.value = true;
  }
}

const isEdit = computed(() => Boolean(props.service?.id));

async function loadPresets() {
  if (isEdit.value || presets.value.length) return;
  presetsLoading.value = true;
  presetsError.value = "";
  try {
    presets.value = await listPresets();
  } catch (error) {
    presetsError.value = normalizeError(error, t("service.form.presets.loadError"));
  } finally {
    presetsLoading.value = false;
  }
}

watch(
  () => form.value.managed,
  (managed) => {
    const preset = presets.value.find((item) => item.id === selectedPresetId.value);
    if (preset) form.value.image = managed ? preset.image : "";
  },
);

const serviceRoles = computed(() => {
  if (props.service?.service_roles?.length) return props.service.service_roles;
  const slug = String(form.value.slug || "").trim();
  if (!/^[a-z0-9][a-z0-9-]{0,38}[a-z0-9]$/.test(slug)) return [];
  const roles = [`svc-${slug}-read`, `svc-${slug}-write`];
  for (const endpoint of form.value.endpoints || []) {
    if (!endpoint.tunnel_enabled) continue;
    const name = String(endpoint.name || "").trim();
    if (!name) continue;
    const suffix = name === DEFAULT_ENDPOINT_NAME ? "tunnel" : `${name}-tunnel`;
    roles.push(`svc-${slug}-${suffix}`);
  }
  return roles;
});

const managedEnvKeys = computed(() =>
  (props.service?.env || []).map((item) => item?.key).filter(Boolean),
);

const serverErrorMessage = computed(() => {
  if (!serverError.value) return "";
  const { message, field } = serverError.value;
  return field
    ? t("service.form.serverErrorField", { message, field })
    : message;
});

function nextEndpointKey() {
  endpointSequence += 1;
  return endpointSequence;
}

function blankS3() {
  return {
    endpoint: "",
    bucket: "",
    signing: false,
    virtual_host: false,
    presigned: false,
    presigned_passthrough: false,
    region: "us-east-1",
    access_key_env: "",
    secret_key_env: "",
    access_key: "",
    secret_key: "",
    secret_key_set: false,
  };
}

function endpointPrefix(slug, name) {
  const cleanSlug = String(slug || "").trim();
  const cleanName = String(name || "").trim();
  if (!cleanName) return cleanSlug ? `/${cleanSlug}` : "";
  return cleanSlug ? `/${cleanSlug}/${cleanName}` : `/${cleanName}`;
}

function blankEndpoint(name = DEFAULT_ENDPOINT_NAME, slug = "") {
  return {
    key: nextEndpointKey(),
    name,
    internal_port: 8080,
    prefix: name === DEFAULT_ENDPOINT_NAME ? "" : endpointPrefix(slug, name),
    prefixTouched: name === DEFAULT_ENDPOINT_NAME,
    kind: "http",
    upstream: "",
    ws_upstream: "",
    strip_prefix: false,
    app_subpath: false,
    login: false,
    profile: "default",
    roles: "",
    write_roles: "",
    allow_all_authenticated: false,
    rate_limit_rps: "",
    rate_limit_burst: "",
    s3: blankS3(),
    tunnel_enabled: false,
    tunnel_name: "",
    tunnel_host: "",
  };
}

function blankForm() {
  return {
    slug: "",
    name: "",
    description: "",
    managed: true,
    image: "",
    restart_policy: "unless-stopped",
    enabled: true,
    volumes: "",
    command: "",
    healthcheck: "",
    advanced_yaml: "",
    endpoints: [blankEndpoint()],
  };
}

function fillSlug(value, slug) {
  if (typeof value === "string") return value.replaceAll("{slug}", slug);
  if (Array.isArray(value)) return value.map((item) => fillSlug(item, slug));
  if (value && typeof value === "object") {
    return Object.fromEntries(
      Object.entries(value).map(([key, item]) => [key, fillSlug(item, slug)]),
    );
  }
  return value;
}

function presetEndpoint(slug, spec) {
  const endpoint = blankEndpoint(spec.name || DEFAULT_ENDPOINT_NAME, slug);
  const filled = fillSlug(spec, slug);
  Object.assign(endpoint, filled);
  endpoint.key = nextEndpointKey();
  endpoint.prefixTouched = true;
  endpoint.s3 = { ...blankS3(), ...(filled.s3 || {}) };
  endpoint.tunnel_name = "";
  endpoint.tunnel_host = "";
  return endpoint;
}

function applyPreset(preset) {
  const managed = Boolean(form.value.managed);
  const base = blankForm();
  form.value = {
    ...base,
    slug: preset.id,
    name: preset.name,
    managed,
    image: managed ? preset.image || "" : "",
    command: preset.command || "",
    endpoints: preset.endpoints.map((spec) => presetEndpoint(preset.id, spec)),
  };
  selectedPresetId.value = preset.id;
  advancedOpen.value = hasAdvancedContainerValues(form.value);
  errors.value = {};
  serverError.value = null;
}

function selectPreset(id) {
  const preset = presets.value.find((item) => item.id === id);
  if (preset) applyPreset(preset);
}

function listText(values) {
  return Array.isArray(values) ? values.join("\n") : "";
}

function serviceApiEndpoints(service) {
  if (Array.isArray(service?.endpoints) && service.endpoints.length) {
    return service.endpoints;
  }
  return [
    {
      ...(service?.route || {}),
      id: null,
      name: DEFAULT_ENDPOINT_NAME,
      internal_port: service?.internal_port ?? 8080,
      tunnel_enabled: Boolean(service?.tunnel_enabled),
      tunnel_name: service?.tunnel_enabled ? service?.slug || null : null,
    },
  ];
}

function formEndpoint(endpoint, service) {
  const kind = endpoint.kind || "http";
  const name = endpoint.name || DEFAULT_ENDPOINT_NAME;
  const s3 = endpoint.s3 || {};
  const slug = String(service?.slug || "").trim();
  const autoTunnelName =
    name === DEFAULT_ENDPOINT_NAME ? slug : `${slug}-${name}`;
  const tunnelName =
    endpoint.tunnel_enabled &&
    endpoint.tunnel_name &&
    endpoint.tunnel_name !== autoTunnelName
      ? endpoint.tunnel_name
      : "";

  return {
    key: nextEndpointKey(),
    name,
    internal_port: endpoint.internal_port ?? service?.internal_port ?? 8080,
    prefix: endpoint.prefix || "",
    prefixTouched: true,
    kind,
    upstream: endpoint.upstream || "",
    ws_upstream: endpoint.ws_upstream || "",
    strip_prefix: Boolean(endpoint.strip_prefix) || Boolean(endpoint.app_subpath),
    app_subpath: Boolean(endpoint.app_subpath),
    login: Boolean(endpoint.login),
    profile:
      endpoint.profile || (kind === "ws" ? "stream" : kind === "s3" ? "" : "default"),
    roles: listText(endpoint.roles),
    write_roles: listText(endpoint.write_roles),
    allow_all_authenticated: Boolean(endpoint.allow_all_authenticated),
    rate_limit_rps: endpoint.rate_limit_rps ?? "",
    rate_limit_burst: endpoint.rate_limit_burst ?? "",
    s3: {
      endpoint: s3.endpoint || "",
      bucket: s3.bucket || "",
      signing: Boolean(s3.signing),
      virtual_host: Boolean(s3.virtual_host),
      presigned: Boolean(s3.presigned),
      presigned_passthrough: Boolean(s3.presigned_passthrough),
      region: s3.region || "us-east-1",
      access_key_env: s3.access_key_env || "",
      secret_key_env: s3.secret_key_env || "",
      access_key: s3.access_key || "",
      secret_key: "",
      secret_key_set: Boolean(s3.secret_key_set),
    },
    tunnel_enabled: Boolean(endpoint.tunnel_enabled),
    tunnel_name: tunnelName,
    tunnel_host: endpoint.tunnel_host || "",
  };
}

function endpointPortMap(service) {
  const ports = {};
  for (const endpoint of serviceApiEndpoints(service)) {
    ports[endpoint.name || DEFAULT_ENDPOINT_NAME] = Number(endpoint.internal_port);
  }
  return ports;
}

function containerSnapshot(service) {
  return {
    image: String(service?.image || "").trim(),
    volumes: parseVolumes(listText(service?.volumes)),
    command: String(service?.command || "").trim(),
    healthcheck: String(service?.healthcheck || "").trim(),
    advanced_yaml: String(service?.advanced_yaml || "").trim(),
    restart_policy: String(service?.restart_policy || "").trim(),
    ports: endpointPortMap(service),
  };
}

function currentContainerSnapshot() {
  const ports = {};
  for (const endpoint of form.value.endpoints || []) {
    ports[endpoint.name || DEFAULT_ENDPOINT_NAME] = Number(endpoint.internal_port);
  }
  return {
    image: String(form.value.image || "").trim(),
    volumes: parseVolumes(form.value.volumes),
    command: String(form.value.command || "").trim(),
    healthcheck: String(form.value.healthcheck || "").trim(),
    advanced_yaml: String(form.value.advanced_yaml || "").trim(),
    restart_policy: String(form.value.restart_policy || "").trim(),
    ports,
  };
}

function samePorts(base, current) {
  const baseEntries = Object.entries(base);
  const currentEntries = Object.entries(current);
  return (
    baseEntries.length === currentEntries.length &&
    baseEntries.every(([name, port]) => current[name] === port)
  );
}

function containerFieldsChanged() {
  if (!form.value.managed) return false;
  if (!isEdit.value) return true;
  const base = baseline.value;
  if (!base) return true;
  const current = currentContainerSnapshot();
  return (
    base.image !== current.image ||
    base.volumes.join("\n") !== current.volumes.join("\n") ||
    base.command !== current.command ||
    base.healthcheck !== current.healthcheck ||
    base.advanced_yaml !== current.advanced_yaml ||
    base.restart_policy !== current.restart_policy ||
    !samePorts(base.ports, current.ports)
  );
}

function resetForm() {
  const service = props.service;
  errors.value = {};
  serverError.value = null;
  applyError.value = "";
  applyOutput.value = "";
  baseline.value = null;

  if (!service?.id) {
    form.value = blankForm();
    selectedPresetId.value = "";
    advancedOpen.value = false;
    return;
  }

  baseline.value = containerSnapshot(service);
  form.value = {
    slug: service.slug || "",
    name: service.name || "",
    description: service.description || "",
    managed: Boolean(service.image),
    image: service.image || "",
    restart_policy: service.restart_policy || "unless-stopped",
    enabled: service.enabled !== false,
    volumes: listText(service.volumes),
    command: service.command || "",
    healthcheck: service.healthcheck || "",
    advanced_yaml: service.advanced_yaml || "",
    endpoints: serviceApiEndpoints(service).map((endpoint) =>
      formEndpoint(endpoint, service),
    ),
  };
  advancedOpen.value = hasAdvancedContainerValues(form.value);
}

watch(
  [open, () => props.service?.id],
  ([isOpen]) => {
    if (isOpen) {
      resetForm();
      loadPresets();
    }
    if (!isOpen || isEdit.value) guideOpen.value = false;
  },
  { immediate: true },
);

watch(
  () => form.value.slug,
  (slug) => {
    for (const endpoint of form.value.endpoints || []) {
      if (endpoint.name === DEFAULT_ENDPOINT_NAME || endpoint.prefixTouched) continue;
      endpoint.prefix = endpointPrefix(slug, endpoint.name);
    }
  },
);

function onEndpointPrefixInput(endpoint) {
  endpoint.prefixTouched = true;
}

function onEndpointNameInput(endpoint) {
  if (!endpoint.prefixTouched) {
    endpoint.prefix = endpointPrefix(form.value.slug, endpoint.name);
  }
}

function addEndpoint() {
  const names = new Set(
    (form.value.endpoints || []).map((endpoint) => String(endpoint.name || "").trim()),
  );
  let counter = 1;
  while (names.has(`endpoint-${counter}`)) counter += 1;
  const name = `endpoint-${counter}`;
  form.value.endpoints.push(blankEndpoint(name, form.value.slug));
  errors.value = {};
}

function removeEndpoint(index) {
  if (index <= 0) return;
  form.value.endpoints.splice(index, 1);
  errors.value = {};
}

function close() {
  open.value = false;
}

function parseRoles(value) {
  const seen = new Set();
  const result = [];
  for (const entry of String(value || "").split(/[,\n]/)) {
    const role = entry.trim();
    if (!role || seen.has(role)) continue;
    seen.add(role);
    result.push(role);
  }
  return result;
}

function parseVolumes(value) {
  return String(value || "")
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);
}

function roleListValid(roles) {
  return roles.every((role) => /^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/.test(role));
}

function volumeEntryValid(item) {
  if (!item || item.length > 512 || item.startsWith("-")) return false;
  if (item.includes("\\") || item.startsWith("/") || /^[A-Za-z]:[\\/]/.test(item)) return false;
  const source = item.split(":", 1)[0];
  if (source.startsWith("./")) {
    return !source.split("/").some((segment) => segment === "..");
  }
  return /^[A-Za-z0-9][A-Za-z0-9_.-]*$/.test(source);
}

function normalizePrefix(value) {
  return String(value || "").trim().replace(/\/+$/, "");
}

function validateEndpoint(endpoint, index, next, names, prefixes, tunnels, value) {
  const key = (field) => `endpoints.${index}.${field}`;
  const name = String(endpoint.name || "").trim();

  if (!name) {
    next[key("name")] = t("service.form.errors.endpointNameRequired");
  } else if (!ENDPOINT_NAME_RE.test(name)) {
    next[key("name")] = t("service.form.errors.endpointNameFormat");
  } else if (names.has(name)) {
    next[key("name")] = t("service.form.errors.endpointNameDuplicate");
  } else {
    names.set(name, index);
  }

  const port = Number(endpoint.internal_port);
  if (!Number.isInteger(port) || port < 1 || port > 65535) {
    next[key("internal_port")] = t("service.form.errors.port");
  }

  const prefix = normalizePrefix(endpoint.prefix);
  if (!prefix) {
    next[key("prefix")] = t("service.form.errors.prefixRequired");
  } else if (
    prefix === "/" ||
    !PREFIX_RE.test(prefix) ||
    prefix.split("/").some((segment) => segment === "." || segment === "..")
  ) {
    next[key("prefix")] = t("service.form.errors.prefixFormat");
  } else if (prefixes.has(prefix)) {
    next[key("prefix")] = t("service.form.errors.prefixDuplicate");
  } else {
    prefixes.set(prefix, index);
  }

  const roles = parseRoles(endpoint.roles);
  const writeRoles = parseRoles(endpoint.write_roles);
  if (!roleListValid(roles)) next[key("roles")] = t("service.form.errors.roles");
  if (!roleListValid(writeRoles)) next[key("write_roles")] = t("service.form.errors.roles");

  if (endpoint.allow_all_authenticated && (roles.length || writeRoles.length)) {
    next[key("allow_all_authenticated")] = t("service.form.errors.allowAllConflict");
  }

  const rpsRaw = endpoint.rate_limit_rps;
  const burstRaw = endpoint.rate_limit_burst;
  const rpsBlank = rpsRaw === "" || rpsRaw === null || rpsRaw === undefined;
  const burstBlank = burstRaw === "" || burstRaw === null || burstRaw === undefined;
  const rateLimitRps = optionalInteger(rpsRaw);
  const rateLimitBurst = optionalInteger(burstRaw);

  if (!rpsBlank) {
    if (!Number.isInteger(rateLimitRps) || rateLimitRps < 0) {
      next[key("rate_limit_rps")] = t("service.form.errors.rateLimitRps");
    }
  }

  if (!burstBlank) {
    if (!Number.isInteger(rateLimitBurst) || rateLimitBurst < 1) {
      next[key("rate_limit_burst")] = t("service.form.errors.rateLimitBurst");
    } else if (rpsBlank) {
      next[key("rate_limit_burst")] = t("service.form.errors.rateLimitBurstNoRps");
    } else if (rateLimitRps === 0) {
      next[key("rate_limit_burst")] = t("service.form.errors.rateLimitBurstDisabled");
    } else if (
      Number.isInteger(rateLimitRps) &&
      rateLimitRps > 0 &&
      rateLimitBurst < rateLimitRps
    ) {
      next[key("rate_limit_burst")] = t("service.form.errors.rateLimitBurstTooSmall");
    }
  }

  if (endpoint.kind === "http" && !String(endpoint.upstream || "").trim()) {
    next[key("upstream")] = t("service.form.errors.upstreamRequired");
  }
  if (
    endpoint.kind === "http" &&
    String(endpoint.ws_upstream || "").trim() &&
    !roles.length &&
    !endpoint.allow_all_authenticated
  ) {
    next[key("roles")] = next[key("roles")] || t("service.form.errors.httpWsRoles");
  }
  if (endpoint.kind === "ws") {
    if (!String(endpoint.ws_upstream || "").trim()) {
      next[key("ws_upstream")] = t("service.form.errors.wsUpstreamRequired");
    }
    if (!roles.length && !endpoint.allow_all_authenticated) {
      next[key("roles")] = next[key("roles")] || t("service.form.errors.wsRoles");
    }
  }
  if (endpoint.kind === "tcp" && !endpoint.tunnel_enabled) {
    next[key("tunnel_enabled")] = t("service.form.errors.tcpTunnelRequired");
  }

  const s3 = endpoint.s3 || {};
  if (endpoint.kind === "s3") {
    if (!String(s3.endpoint || "").trim()) {
      next[key("s3.endpoint")] = t("service.form.errors.s3Endpoint");
    }
    if (!String(s3.bucket || "").trim()) {
      next[key("s3.bucket")] = t("service.form.errors.s3Bucket");
    }
    if (s3.signing) {
      const accessEnv = String(s3.access_key_env || "").trim();
      const secretEnv = String(s3.secret_key_env || "").trim();
      const accessKey = String(s3.access_key || "").trim();
      const secretKey = String(s3.secret_key || "").trim();
      const usesEnv = Boolean(accessEnv || secretEnv);
      if (usesEnv) {
        if (!/^[A-Za-z_][A-Za-z0-9_]*$/.test(accessEnv)) {
          next[key("s3.access_key_env")] = t("service.form.errors.s3Keys");
        }
        if (!/^[A-Za-z_][A-Za-z0-9_]*$/.test(secretEnv)) {
          next[key("s3.secret_key_env")] = t("service.form.errors.s3Keys");
        }
        if (accessKey || secretKey) {
          next[key("s3.access_key")] = t("service.form.errors.s3CredentialConflict");
        }
      } else {
        if (!accessKey) {
          next[key("s3.access_key")] = t("service.form.errors.s3AccessKey");
        }
        if (!secretKey && !s3.secret_key_set) {
          next[key("s3.secret_key")] = t("service.form.errors.s3SecretKey");
        }
      }
      if (!roles.length && !endpoint.allow_all_authenticated) {
        next[key("roles")] = next[key("roles")] || t("service.form.errors.s3Roles");
      }
    }
  }

  if (endpoint.tunnel_enabled) {
    const tunnelName = String(endpoint.tunnel_name || "").trim();
    if (tunnelName) {
      if (!TUNNEL_NAME_RE.test(tunnelName)) {
        next[key("tunnel_name")] = t("service.form.errors.endpointTunnelNameFormat");
      } else if (tunnels.has(tunnelName)) {
        next[key("tunnel_name")] = t("service.form.errors.endpointTunnelNameDuplicate");
      } else {
        tunnels.set(tunnelName, index);
      }
    } else {
      const slug = String(value.slug || "").trim();
      const resolved = name === DEFAULT_ENDPOINT_NAME ? slug : `${slug}-${name}`;
      if (resolved) {
        if (tunnels.has(resolved)) {
          next[key("tunnel_name")] = t("service.form.errors.endpointTunnelNameDuplicate");
        } else {
          tunnels.set(resolved, index);
        }
      }
    }
  }

  const tunnelHost = String(endpoint.tunnel_host || "")
    .trim()
    .replace(/\.$/, "")
    .toLowerCase();
  if (tunnelHost) {
    if (Boolean(value.managed)) {
      next[key("tunnel_host")] = t("service.form.errors.endpointTunnelHostUnmanaged");
    } else if (!HOST_TARGET_ALIASES.has(tunnelHost)) {
      next[key("tunnel_host")] = t("service.form.errors.endpointTunnelHost");
    }
  }
}

function validate() {
  const next = {};
  const value = form.value;

  if (!isEdit.value) {
    const slug = String(value.slug || "").trim();
    if (!slug) next.slug = t("service.form.errors.slugRequired");
    else if (!/^[a-z0-9][a-z0-9-]{0,38}[a-z0-9]$/.test(slug)) {
      next.slug = t("service.form.errors.slugFormat");
    }
  }

  const name = String(value.name || "").trim();
  if (!name) next.name = t("service.form.errors.nameRequired");
  else if (name.length > 120 || name.includes("\n")) {
    next.name = t("service.form.errors.nameLength");
  }

  if (value.managed) {
    if (!String(value.image || "").trim()) next.image = t("service.form.errors.imageRequired");

    if (!/^(no|always|unless-stopped|on-failure(?::[0-9]+)?)$/.test(value.restart_policy)) {
      next.restart_policy = t("service.form.errors.restart");
    }

    const volumes = parseVolumes(value.volumes);
    if (!volumes.every(volumeEntryValid)) {
      next.volumes = t("service.form.errors.volume");
    }
  }

  const endpoints = Array.isArray(value.endpoints) ? value.endpoints : [];
  if (!endpoints.length) {
    next.endpoints = t("service.form.errors.endpointRequired");
  } else {
    const names = new Map();
    const prefixes = new Map();
    const tunnels = new Map();
    endpoints.forEach((endpoint, index) => {
      validateEndpoint(endpoint, index, next, names, prefixes, tunnels, value);
    });
    if (!names.has(DEFAULT_ENDPOINT_NAME)) {
      next.endpoints = t("service.form.errors.defaultEndpointRequired");
    }
  }

  errors.value = next;
  openAdvancedForFields(next);
  return Object.keys(next).length === 0;
}

function optionalText(value) {
  const text = String(value || "").trim();
  return text ? text : null;
}

function buildEndpointPayload(endpoint) {
  const kind = endpoint.kind;
  const s3 = endpoint.s3 || {};
  return {
    name: String(endpoint.name || "").trim(),
    internal_port: Number(endpoint.internal_port),
    prefix: normalizePrefix(endpoint.prefix),
    kind,
    upstream: kind === "s3" || kind === "tcp" ? null : optionalText(endpoint.upstream),
    ws_upstream: kind === "s3" || kind === "tcp" ? null : optionalText(endpoint.ws_upstream),
    strip_prefix:
      kind === "s3" || kind === "tcp"
        ? false
        : Boolean(endpoint.strip_prefix) || Boolean(endpoint.app_subpath),
    app_subpath: kind === "s3" || kind === "tcp" ? false : Boolean(endpoint.app_subpath),
    login: kind === "tcp" ? false : Boolean(endpoint.login),
    profile:
      kind === "http"
        ? endpoint.profile || "default"
        : kind === "ws"
          ? "stream"
          : null,
    roles: kind === "tcp" ? [] : parseRoles(endpoint.roles),
    write_roles: kind === "tcp" ? [] : parseRoles(endpoint.write_roles),
    allow_all_authenticated: kind === "tcp" ? false : Boolean(endpoint.allow_all_authenticated),
    rate_limit_rps: kind === "tcp" ? null : optionalInteger(endpoint.rate_limit_rps),
    rate_limit_burst: kind === "tcp" ? null : optionalInteger(endpoint.rate_limit_burst),
    s3:
      kind === "s3"
        ? {
            endpoint: String(s3.endpoint || "").trim(),
            bucket: String(s3.bucket || "").trim(),
            signing: Boolean(s3.signing),
            virtual_host: Boolean(s3.virtual_host),
            presigned: Boolean(s3.presigned),
            presigned_passthrough: Boolean(s3.presigned_passthrough),
            region: String(s3.region || "").trim() || "us-east-1",
            access_key_env: s3.signing ? optionalText(s3.access_key_env) : null,
            secret_key_env: s3.signing ? optionalText(s3.secret_key_env) : null,
            access_key:
              s3.signing && !optionalText(s3.access_key_env)
                ? optionalText(s3.access_key)
                : null,
            secret_key:
              s3.signing && !optionalText(s3.secret_key_env)
                ? optionalText(s3.secret_key)
                : null,
          }
        : null,
    tunnel_enabled: Boolean(endpoint.tunnel_enabled),
    tunnel_name: endpoint.tunnel_enabled
      ? optionalText(endpoint.tunnel_name)
      : null,
    tunnel_host:
      endpoint.tunnel_enabled && !form.value.managed
        ? optionalText(endpoint.tunnel_host)
        : null,
  };
}

function buildPayload() {
  const value = form.value;
  const managed = Boolean(value.managed);
  const payload = {
    name: String(value.name || "").trim(),
    description: optionalText(value.description),
    image: managed ? String(value.image || "").trim() : "",
    enabled: Boolean(value.enabled),
    endpoints: value.endpoints.map((endpoint) => buildEndpointPayload(endpoint)),
  };

  if (managed) {
    payload.restart_policy = value.restart_policy;
    payload.volumes = parseVolumes(value.volumes);
    payload.command = optionalText(value.command);
    payload.healthcheck = optionalText(value.healthcheck);
    payload.advanced_yaml = optionalText(value.advanced_yaml);
  }

  if (!isEdit.value) payload.slug = String(value.slug || "").trim();
  return payload;
}

const ENDPOINT_SERVER_FIELDS = new Set([
  "internal_port",
  "tunnel_enabled",
  "tunnel_name",
  "tunnel_host",
  "prefix",
  "kind",
  "upstream",
  "ws_upstream",
  "strip_prefix",
  "app_subpath",
  "login",
  "profile",
  "roles",
  "write_roles",
  "allow_all_authenticated",
  "rate_limit_rps",
  "rate_limit_burst",
]);

function mapServerField(field) {
  if (!field) return "";
  if (field === "endpoints" || field.startsWith("endpoints.")) return field;
  if (field.startsWith("route.")) return `endpoints.0.${field.slice("route.".length)}`;
  if (ENDPOINT_SERVER_FIELDS.has(field)) return `endpoints.0.${field}`;
  return field;
}

async function applyContainer(saved) {
  applying.value = true;
  applyError.value = "";
  applyOutput.value = "";
  try {
    const result = await store.deploy(saved.id);
    applyOutput.value = result?.output || "";
    ui.notify(t("service.form.containerApplied"), "info");
    return true;
  } catch (err) {
    const normalized = normalizeError(err);
    applyError.value = normalized.message || t("service.form.errorFallback");
    applyOutput.value = normalized.payload?.output || "";
    const detail = [applyError.value, applyOutput.value].filter(Boolean).join(" ");
    ui.notify(
      t("service.form.containerApplyFailed", { detail }),
      "error",
      12000,
    );
    return false;
  } finally {
    applying.value = false;
  }
}

async function submit() {
  if (saving.value || !validate()) return;

  saving.value = true;
  serverError.value = null;
  applyError.value = "";
  applyOutput.value = "";
  const wasCreate = !isEdit.value;
  try {
    const shouldApply = containerFieldsChanged();
    const payload = buildPayload();
    const saved = isEdit.value
      ? await store.update(props.service.id, { ...payload, version: props.service.version })
      : await store.create(payload);
    ui.notify(t(isEdit.value ? "service.form.updated" : "service.form.created"), "info");
    const applied = shouldApply ? await applyContainer(saved) : true;
    emit("saved", saved);
    if (applied || wasCreate) open.value = false;
  } catch (err) {
    const normalized = normalizeError(err);
    const message = normalized.message || t("service.form.errorFallback");
    const field = mapServerField(normalized.field);
    if (ADVANCED_CONTAINER_FIELDS.includes(field)) {
      advancedOpen.value = true;
    }
    if (field.startsWith("endpoints.")) {
      errors.value = { ...errors.value, [field]: message };
      serverError.value = null;
    } else {
      serverError.value = {
        message,
        field: field || "",
      };
    }
  } finally {
    saving.value = false;
  }
}
</script>

<style scoped lang="scss">
.serviceForm__presets {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 14px 16px;
  border: 1px solid var(--line);
  border-left: 3px solid var(--accent-rail);
  border-radius: var(--radius-lg);
  background: var(--surface);
}

.serviceForm__presetHeader {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 4px 8px;
}

.serviceForm__presetTitle {
  margin: 0;
  font-size: 13.5px;
  font-weight: 600;
}

.serviceForm {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.serviceForm__serverError {
  margin-bottom: 2px;
}

.serviceForm__applyOutput {
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.serviceForm__output {
  max-height: 220px;
  margin: 0;
  padding: 12px 14px;
  overflow: auto;
  overflow: overlay;
  overscroll-behavior: contain;
  border-radius: var(--radius);
  background: var(--rail);
  color: var(--rail-ink);
  font-family: var(--font-mono);
  font-size: 11.5px;
  line-height: 1.6;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.serviceForm__managedEnv {
  margin-top: 4px;
  overflow-wrap: anywhere;
}

.serviceForm__guidePrompt {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px 16px;
  padding: 10px 12px;
  border: 1px solid var(--line);
  border-radius: var(--radius-lg);
  background: var(--accent-soft);
}

.serviceForm__guideCopy {
  min-width: 0;
}

.serviceForm__guideTitle {
  color: var(--ink);
  font-size: 12.5px;
  font-weight: 600;
}

.serviceForm__guideBody {
  color: var(--ink-2);
  font-size: 12px;
}

.serviceForm__section {
  min-width: 0;
  overflow: hidden;
  border: 1px solid var(--line);
  border-radius: var(--radius-lg);
  background: var(--surface);
}

.serviceForm__sectionHead {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  padding: 13px 16px;
  border-bottom: 1px solid var(--line);
  background: var(--surface-2);
}

.serviceForm__sectionIndex {
  display: grid;
  place-items: center;
  flex: none;
  width: 24px;
  height: 24px;
  margin-top: 1px;
  border-radius: 999px;
  background: var(--accent-soft);
  color: var(--accent);
  font-family: var(--font-mono);
  font-size: 10px;
  font-weight: 600;
}

.serviceForm__sectionCopy {
  min-width: 0;
}

.serviceForm__sectionTitle {
  font-size: 13.5px;
  font-weight: 600;
  letter-spacing: -0.005em;
}

.serviceForm__sectionHint {
  margin-top: 3px;
  color: var(--ink-3);
  font-size: 11.5px;
}

.serviceForm__group {
  min-width: 0;
  margin: 0;
  padding: 16px;
  border: 0;
}

.serviceForm__advanced {
  border: 1px solid var(--line);
  border-radius: var(--radius);
  background: var(--surface-2);
}

.serviceForm__advancedSummary {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 12px;
  list-style: none;
  cursor: pointer;
}

.serviceForm__advancedSummary::-webkit-details-marker {
  display: none;
}

.serviceForm__advancedTitle {
  font-size: 12px;
  font-weight: 600;
}

.serviceForm__advancedSummary .field__hint {
  flex: 1;
  min-width: 0;
}

.serviceForm__advancedIcon {
  flex: none;
  color: var(--ink-3);
  transition: transform 0.15s ease;
}

.serviceForm__advanced[open] .serviceForm__advancedIcon {
  transform: rotate(180deg);
}

.serviceForm__grid--advanced {
  padding: 0 12px 12px;
}

.serviceForm__grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px 16px;
}

.endpointCard {
  padding: 14px;
  border: 1px solid var(--line);
  border-radius: var(--radius-lg);
  background: var(--surface);

  & + & {
    margin-top: 12px;
  }
}

.endpointCard__head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px 12px;
  margin-bottom: 12px;
}

.endpointCard__title {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.endpointCard__name {
  overflow: hidden;
  color: var(--ink);
  font-size: 12.5px;
  font-weight: 600;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.endpointCard__badge {
  padding: 0 5px;
  border: 1px solid var(--line-strong);
  border-radius: 2px;
  color: var(--ink-3);
  font-size: 9.5px;
  letter-spacing: 0.05em;
  text-transform: uppercase;
}

.serviceForm__endpointActions {
  margin-top: 12px;
}

.field {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}

.field--wide {
  grid-column: 1 / -1;
}

.field__input {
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

  &[aria-invalid="true"] {
    border-color: var(--err);
  }

  &[type="number"] {
    appearance: textfield;
  }
}

textarea.field__input {
  resize: vertical;
}

.field__hint {
  color: var(--ink-3);
  font-size: 11px;
}

.field__error {
  color: var(--err);
  font-size: 11.5px;
}

.check {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 7px;
  min-width: 0;
  color: var(--ink);
  font-size: 12.5px;

  input {
    flex: none;
    accent-color: var(--accent);
  }
}

.check.field--wide {
  flex-wrap: wrap;

  .field__error {
    flex-basis: 100%;
    margin-left: 20px;
  }
}

.serviceForm__checkHint {
  flex-basis: 100%;
  margin-left: 20px;
}

@media (max-width: 680px) {
  .serviceForm__grid {
    grid-template-columns: 1fr;
  }
}
</style>
