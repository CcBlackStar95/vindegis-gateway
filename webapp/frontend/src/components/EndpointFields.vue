<template>
  <div class="endpointFields">
    <div class="serviceForm__grid">
      <p class="endpointFields__label field--wide">{{ t("service.form.route") }}</p>

      <div v-if="!isDefault" class="field">
        <FieldLabel
          :html-for="fieldId('name')"
          :text="t('service.form.endpointName')"
          :field="t('service.form.endpointName')"
          :help="t('service.form.help.endpointName')"
        />
        <input
          :id="fieldId('name')"
          v-model="endpoint.name"
          class="field__input mono"
          type="text"
          maxlength="32"
          autocomplete="off"
          autocapitalize="none"
          spellcheck="false"
          :aria-invalid="Boolean(error('name'))"
          :aria-describedby="error('name') ? `${fieldId('name')}-error` : undefined"
          @input="$emit('name-input')"
        />
        <p class="field__hint">{{ t("service.form.endpointNameHint") }}</p>
        <p v-if="error('name')" :id="`${fieldId('name')}-error`" class="field__error" role="alert">
          {{ error("name") }}
        </p>
      </div>

      <div class="field">
        <FieldLabel
          :html-for="fieldId('port')"
          :text="t('service.form.endpointPort')"
          :field="t('service.form.endpointPort')"
          :help="t('service.form.help.endpointPort')"
        />
        <input
          :id="fieldId('port')"
          v-model="endpoint.internal_port"
          class="field__input mono"
          type="number"
          min="1"
          max="65535"
          step="1"
          :aria-invalid="Boolean(error('internal_port'))"
          :aria-describedby="error('internal_port') ? `${fieldId('port')}-error` : undefined"
        />
        <p
          v-if="error('internal_port')"
          :id="`${fieldId('port')}-error`"
          class="field__error"
          role="alert"
        >
          {{ error("internal_port") }}
        </p>
      </div>

      <div class="field">
        <FieldLabel
          :html-for="fieldId('prefix')"
          :text="t('service.form.prefix')"
          :field="t('service.form.prefix')"
          :help="t('service.form.help.prefix')"
        />
        <input
          :id="fieldId('prefix')"
          v-model="endpoint.prefix"
          class="field__input mono"
          :data-form-tour="isDefault ? 'prefix' : undefined"
          type="text"
          maxlength="200"
          autocomplete="off"
          spellcheck="false"
          :aria-invalid="Boolean(error('prefix'))"
          :aria-describedby="error('prefix') ? `${fieldId('prefix')}-error` : undefined"
          @input="$emit('prefix-input')"
        />
        <p v-if="error('prefix')" :id="`${fieldId('prefix')}-error`" class="field__error" role="alert">
          {{ error("prefix") }}
        </p>
      </div>

      <div class="field">
        <FieldLabel
          :html-for="fieldId('kind')"
          :text="t('service.form.kind')"
          :field="t('service.form.kind')"
          :help="t('service.form.help.kind')"
        />
        <select
          :id="fieldId('kind')"
          v-model="endpoint.kind"
          class="field__input"
          :aria-invalid="Boolean(error('kind'))"
          :aria-describedby="error('kind') ? `${fieldId('kind')}-error` : undefined"
          @change="onKindChange"
        >
          <option value="http">{{ t("services.kindHttp") }}</option>
          <option value="ws">{{ t("services.kindWs") }}</option>
          <option value="s3">{{ t("services.kindS3") }}</option>
          <option value="tcp">{{ t("services.kindTcp") }}</option>
        </select>
        <p v-if="error('kind')" :id="`${fieldId('kind')}-error`" class="field__error" role="alert">
          {{ error("kind") }}
        </p>
      </div>

      <div v-if="endpoint.kind !== 's3' && endpoint.kind !== 'tcp'" class="field">
        <FieldLabel
          :html-for="fieldId('upstream')"
          :text="t('service.form.upstream')"
          :field="t('service.form.upstream')"
          :help="t('service.form.help.upstream')"
        />
        <input
          :id="fieldId('upstream')"
          v-model="endpoint.upstream"
          class="field__input mono"
          :data-form-tour="isDefault ? 'upstream' : undefined"
          type="text"
          maxlength="500"
          spellcheck="false"
          :aria-invalid="Boolean(error('upstream'))"
          :aria-describedby="error('upstream') ? `${fieldId('upstream')}-error` : undefined"
        />
        <p
          v-if="error('upstream')"
          :id="`${fieldId('upstream')}-error`"
          class="field__error"
          role="alert"
        >
          {{ error("upstream") }}
        </p>
      </div>

      <div v-if="endpoint.kind !== 's3' && endpoint.kind !== 'tcp'" class="field">
        <FieldLabel
          :html-for="fieldId('ws-upstream')"
          :text="
            endpoint.kind === 'http'
              ? t('service.form.wsUpstreamOptional')
              : t('service.form.wsUpstream')
          "
          :field="t('service.form.wsUpstream')"
          :help="t('service.form.help.wsUpstream')"
        />
        <input
          :id="fieldId('ws-upstream')"
          v-model="endpoint.ws_upstream"
          class="field__input mono"
          :data-form-tour="isDefault ? 'ws-upstream' : undefined"
          type="text"
          maxlength="500"
          spellcheck="false"
          :aria-invalid="Boolean(error('ws_upstream'))"
          :aria-describedby="
            error('ws_upstream') ? `${fieldId('ws-upstream')}-error` : undefined
          "
        />
        <p v-if="endpoint.kind === 'http'" class="field__hint">
          {{ t("service.form.wsUpstreamHttpHint") }}
        </p>
        <p
          v-if="error('ws_upstream')"
          :id="`${fieldId('ws-upstream')}-error`"
          class="field__error"
          role="alert"
        >
          {{ error("ws_upstream") }}
        </p>
      </div>

      <div v-if="endpoint.kind === 'http'" class="field">
        <FieldLabel
          :html-for="fieldId('profile')"
          :text="t('service.form.profile')"
          :field="t('service.form.profile')"
          :help="t('service.form.help.profile')"
        />
        <select
          :id="fieldId('profile')"
          v-model="endpoint.profile"
          class="field__input"
          :aria-invalid="Boolean(error('profile'))"
          :aria-describedby="error('profile') ? `${fieldId('profile')}-error` : undefined"
        >
          <option value="default">{{ t("service.form.profileDefault") }}</option>
          <option value="bulk">{{ t("service.form.profileBulk") }}</option>
          <option value="stream">{{ t("service.form.profileStream") }}</option>
        </select>
        <p
          v-if="error('profile')"
          :id="`${fieldId('profile')}-error`"
          class="field__error"
          role="alert"
        >
          {{ error("profile") }}
        </p>
      </div>

      <div v-if="endpoint.kind !== 's3' && endpoint.kind !== 'tcp'" class="check">
        <input
          :id="fieldId('app-subpath')"
          v-model="endpoint.app_subpath"
          type="checkbox"
          @change="onAppSubpathChange"
        />
        <label :for="fieldId('app-subpath')">{{ t("service.form.appSubpath") }}</label>
        <FieldHelp
          :field="t('service.form.appSubpath')"
          :help="t('service.form.help.appSubpath')"
        />
      </div>

      <div v-if="endpoint.kind !== 's3' && endpoint.kind !== 'tcp'" class="check">
        <input
          :id="fieldId('strip')"
          v-model="endpoint.strip_prefix"
          type="checkbox"
          :disabled="endpoint.app_subpath"
        />
        <label :for="fieldId('strip')">{{ t("service.form.stripPrefix") }}</label>
        <FieldHelp
          :field="t('service.form.stripPrefix')"
          :help="t('service.form.help.stripPrefix')"
        />
        <p v-if="endpoint.app_subpath" class="field__hint serviceForm__checkHint">
          {{ t("service.form.appSubpathStripHint") }}
        </p>
      </div>

      <p class="endpointFields__label field--wide">{{ t("service.form.accessSection") }}</p>

      <div v-if="endpoint.kind !== 'tcp'" class="check">
        <input :id="fieldId('login')" v-model="endpoint.login" type="checkbox" />
        <label :for="fieldId('login')">{{ t("service.form.login") }}</label>
        <FieldHelp :field="t('service.form.login')" :help="t('service.form.help.login')" />
      </div>

      <div class="check field--wide">
        <input
          :id="fieldId('allow-all')"
          v-model="endpoint.allow_all_authenticated"
          type="checkbox"
          :aria-invalid="Boolean(error('allow_all_authenticated'))"
          :aria-describedby="
            error('allow_all_authenticated')
              ? `${fieldId('allow-all')}-error`
              : undefined
          "
        />
        <label :for="fieldId('allow-all')">{{ t("service.form.allowAll") }}</label>
        <FieldHelp :field="t('service.form.allowAll')" :help="t('service.form.help.allowAll')" />
        <p
          v-if="error('allow_all_authenticated')"
          :id="`${fieldId('allow-all')}-error`"
          class="field__error"
          role="alert"
        >
          {{ error("allow_all_authenticated") }}
        </p>
      </div>

      <div class="field">
        <FieldLabel
          :html-for="fieldId('roles')"
          :text="t('service.form.roles')"
          :field="t('service.form.roles')"
          :help="t('service.form.help.roles')"
        />
        <textarea
          :id="fieldId('roles')"
          v-model="endpoint.roles"
          class="field__input mono"
          :data-form-tour="isDefault ? 'roles' : undefined"
          rows="3"
          spellcheck="false"
          :aria-invalid="Boolean(error('roles'))"
          :aria-describedby="
            error('roles') ? `${fieldId('roles')}-error ${fieldId('roles')}-hint` : `${fieldId('roles')}-hint`
          "
        />
        <p :id="`${fieldId('roles')}-hint`" class="field__hint">
          {{ t("service.form.rolesHint") }}
        </p>
        <p v-if="error('roles')" :id="`${fieldId('roles')}-error`" class="field__error" role="alert">
          {{ error("roles") }}
        </p>
      </div>

      <div class="field">
        <FieldLabel
          :html-for="fieldId('write-roles')"
          :text="t('service.form.writeRoles')"
          :field="t('service.form.writeRoles')"
          :help="t('service.form.help.writeRoles')"
        />
        <textarea
          :id="fieldId('write-roles')"
          v-model="endpoint.write_roles"
          class="field__input mono"
          rows="3"
          spellcheck="false"
          :aria-invalid="Boolean(error('write_roles'))"
          :aria-describedby="
            error('write_roles') ? `${fieldId('write-roles')}-error` : undefined
          "
        />
        <p
          v-if="error('write_roles')"
          :id="`${fieldId('write-roles')}-error`"
          class="field__error"
          role="alert"
        >
          {{ error("write_roles") }}
        </p>
      </div>

      <p v-if="endpoint.kind === 'tcp'" class="field__hint field--wide">
        {{ t("service.form.tcpHint") }}
      </p>
      <p v-if="endpoint.kind === 'ws'" class="field__hint field--wide">
        {{ t("service.form.wsRolesHint") }}
      </p>
      <p
        v-if="endpoint.kind === 's3' && endpoint.s3.signing"
        class="field__hint field--wide"
      >
        {{ t("service.form.s3SigningHint") }}
      </p>
    </div>

    <div class="endpointFields__rateLimit">
      <h3 class="serviceForm__subhead">{{ t("service.form.rateLimitTitle") }}</h3>
      <p class="field__hint endpointFields__rateHint">
        {{ t("service.form.rateLimitHint") }}
      </p>
      <div class="serviceForm__grid">
        <div class="field">
          <FieldLabel
            :html-for="fieldId('rate-rps')"
            :text="t('service.form.rateLimitRps')"
            :field="t('service.form.rateLimitRps')"
            :help="t('service.form.help.rateLimitRps')"
          />
          <input
            :id="fieldId('rate-rps')"
            v-model="endpoint.rate_limit_rps"
            class="field__input mono"
            type="number"
            min="0"
            step="1"
            inputmode="numeric"
            :aria-invalid="Boolean(fieldError('rate_limit_rps'))"
            :aria-describedby="
              fieldError('rate_limit_rps')
                ? `${fieldId('rate-rps')}-error ${fieldId('rate-rps')}-hint`
                : `${fieldId('rate-rps')}-hint`
            "
          />
          <p :id="`${fieldId('rate-rps')}-hint`" class="field__hint">
            {{ t("service.form.rateLimitRpsHint") }}
          </p>
          <p
            v-if="fieldError('rate_limit_rps')"
            :id="`${fieldId('rate-rps')}-error`"
            class="field__error"
            role="alert"
          >
            {{ fieldError("rate_limit_rps") }}
          </p>
        </div>

        <div class="field">
          <FieldLabel
            :html-for="fieldId('rate-burst')"
            :text="t('service.form.rateLimitBurst')"
            :field="t('service.form.rateLimitBurst')"
            :help="t('service.form.help.rateLimitBurst')"
          />
          <input
            :id="fieldId('rate-burst')"
            v-model="endpoint.rate_limit_burst"
            class="field__input mono"
            type="number"
            min="1"
            step="1"
            inputmode="numeric"
            :aria-invalid="Boolean(fieldError('rate_limit_burst'))"
            :aria-describedby="
              fieldError('rate_limit_burst')
                ? `${fieldId('rate-burst')}-error ${fieldId('rate-burst')}-hint`
                : `${fieldId('rate-burst')}-hint`
            "
          />
          <p :id="`${fieldId('rate-burst')}-hint`" class="field__hint">
            {{ t("service.form.rateLimitBurstHint") }}
          </p>
          <p
            v-if="fieldError('rate_limit_burst')"
            :id="`${fieldId('rate-burst')}-error`"
            class="field__error"
            role="alert"
          >
            {{ fieldError("rate_limit_burst") }}
          </p>
        </div>
      </div>
    </div>

    <div v-if="endpoint.kind === 's3'" class="serviceForm__s3">
      <h3 class="serviceForm__subhead">{{ t("service.form.s3") }}</h3>
      <div class="serviceForm__grid">
        <div class="field">
          <FieldLabel
            :html-for="fieldId('s3-endpoint')"
            :text="t('service.form.s3Endpoint')"
            :field="t('service.form.s3Endpoint')"
            :help="t('service.form.help.s3Endpoint')"
          />
          <input
            :id="fieldId('s3-endpoint')"
            v-model="endpoint.s3.endpoint"
            class="field__input mono"
            :data-form-tour="isDefault ? 's3-endpoint' : undefined"
            type="text"
            maxlength="500"
            spellcheck="false"
            :aria-invalid="Boolean(error('s3.endpoint'))"
            :aria-describedby="
              error('s3.endpoint') ? `${fieldId('s3-endpoint')}-error` : undefined
            "
          />
          <p
            v-if="error('s3.endpoint')"
            :id="`${fieldId('s3-endpoint')}-error`"
            class="field__error"
            role="alert"
          >
            {{ error("s3.endpoint") }}
          </p>
        </div>

        <div class="field">
          <FieldLabel
            :html-for="fieldId('s3-bucket')"
            :text="t('service.form.s3Bucket')"
            :field="t('service.form.s3Bucket')"
            :help="t('service.form.help.s3Bucket')"
          />
          <input
            :id="fieldId('s3-bucket')"
            v-model="endpoint.s3.bucket"
            class="field__input mono"
            type="text"
            maxlength="255"
            spellcheck="false"
            :aria-invalid="Boolean(error('s3.bucket'))"
            :aria-describedby="
              error('s3.bucket') ? `${fieldId('s3-bucket')}-error` : undefined
            "
          />
          <p
            v-if="error('s3.bucket')"
            :id="`${fieldId('s3-bucket')}-error`"
            class="field__error"
            role="alert"
          >
            {{ error("s3.bucket") }}
          </p>
        </div>

        <div class="check field--wide">
          <input :id="fieldId('s3-virtual-host')" v-model="endpoint.s3.virtual_host" type="checkbox" />
          <label :for="fieldId('s3-virtual-host')">
            {{ t("service.form.s3VirtualHost") }}
          </label>
          <FieldHelp
            :field="t('service.form.s3VirtualHost')"
            :help="t('service.form.help.s3VirtualHost')"
          />
        </div>

        <div class="check field--wide">
          <input :id="fieldId('s3-signing')" v-model="endpoint.s3.signing" type="checkbox" />
          <label :for="fieldId('s3-signing')">{{ t("service.form.s3Signing") }}</label>
          <FieldHelp
            :field="t('service.form.s3Signing')"
            :help="t('service.form.help.s3Signing')"
          />
        </div>

        <div class="check field--wide">
          <input
            :id="fieldId('s3-presigned')"
            v-model="endpoint.s3.presigned"
            type="checkbox"
            @change="endpoint.s3.virtual_host = false"
          />
          <label :for="fieldId('s3-presigned')">{{ t("service.form.s3Presigned") }}</label>
          <FieldHelp
            :field="t('service.form.s3Presigned')"
            :help="t('service.form.help.s3Presigned')"
          />
        </div>

        <div
          v-if="endpoint.s3.presigned"
          class="check field--wide"
        >
          <input
            :id="fieldId('s3-presigned-passthrough')"
            v-model="endpoint.s3.presigned_passthrough"
            type="checkbox"
          />
          <label :for="fieldId('s3-presigned-passthrough')">
            {{ t("service.form.s3PresignedPassthrough") }}
          </label>
          <FieldHelp
            :field="t('service.form.s3PresignedPassthrough')"
            :help="t('service.form.help.s3PresignedPassthrough')"
          />
        </div>

        <div class="field">
          <FieldLabel
            :html-for="fieldId('s3-region')"
            :text="t('service.form.s3Region')"
            :field="t('service.form.s3Region')"
            :help="t('service.form.help.s3Region')"
          />
          <input
            :id="fieldId('s3-region')"
            v-model="endpoint.s3.region"
            class="field__input mono"
            type="text"
            maxlength="64"
            spellcheck="false"
          />
        </div>

        <div v-if="endpoint.s3.signing" class="field">
          <FieldLabel
            :html-for="fieldId('s3-access-key')"
            :text="t('service.form.s3AccessKey')"
            :field="t('service.form.s3AccessKey')"
            :help="t('service.form.help.s3AccessKey')"
          />
          <input
            :id="fieldId('s3-access-key')"
            v-model="endpoint.s3.access_key"
            class="field__input mono"
            type="text"
            maxlength="512"
            autocomplete="off"
            spellcheck="false"
            :aria-invalid="Boolean(error('s3.access_key'))"
            :aria-describedby="
              error('s3.access_key') ? `${fieldId('s3-access-key')}-error` : undefined
            "
          />
          <p
            v-if="error('s3.access_key')"
            :id="`${fieldId('s3-access-key')}-error`"
            class="field__error"
            role="alert"
          >
            {{ error("s3.access_key") }}
          </p>
        </div>

        <div v-if="endpoint.s3.signing" class="field">
          <FieldLabel
            :html-for="fieldId('s3-secret-key')"
            :text="t('service.form.s3SecretKey')"
            :field="t('service.form.s3SecretKey')"
            :help="t('service.form.help.s3SecretKey')"
          />
          <input
            :id="fieldId('s3-secret-key')"
            v-model="endpoint.s3.secret_key"
            class="field__input mono"
            type="password"
            maxlength="1024"
            autocomplete="new-password"
            spellcheck="false"
            :placeholder="endpoint.s3.secret_key_set ? t('service.form.s3SecretKeep') : ''"
            :aria-invalid="Boolean(error('s3.secret_key'))"
            :aria-describedby="
              error('s3.secret_key') ? `${fieldId('s3-secret-key')}-error` : undefined
            "
          />
          <p
            v-if="error('s3.secret_key')"
            :id="`${fieldId('s3-secret-key')}-error`"
            class="field__error"
            role="alert"
          >
            {{ error("s3.secret_key") }}
          </p>
        </div>

        <p v-if="endpoint.s3.signing" class="field__hint field--wide">
          {{ t("service.form.s3CredentialsHint") }}
        </p>

        <div v-if="endpoint.s3.signing" class="field">
          <FieldLabel
            :html-for="fieldId('s3-access')"
            :text="t('service.form.s3AccessKeyEnv')"
            :field="t('service.form.s3AccessKeyEnv')"
            :help="t('service.form.help.s3AccessKeyEnv')"
          />
          <input
            :id="fieldId('s3-access')"
            v-model="endpoint.s3.access_key_env"
            class="field__input mono"
            type="text"
            maxlength="128"
            spellcheck="false"
            :aria-invalid="Boolean(error('s3.access_key_env'))"
            :aria-describedby="
              error('s3.access_key_env') || error('s3.secret_key_env')
                ? `${fieldId('s3-keys')}-error`
                : undefined
            "
          />
        </div>

        <div v-if="endpoint.s3.signing" class="field">
          <FieldLabel
            :html-for="fieldId('s3-secret')"
            :text="t('service.form.s3SecretKeyEnv')"
            :field="t('service.form.s3SecretKeyEnv')"
            :help="t('service.form.help.s3SecretKeyEnv')"
          />
          <input
            :id="fieldId('s3-secret')"
            v-model="endpoint.s3.secret_key_env"
            class="field__input mono"
            type="text"
            maxlength="128"
            spellcheck="false"
            :aria-invalid="Boolean(error('s3.secret_key_env'))"
            :aria-describedby="
              error('s3.access_key_env') || error('s3.secret_key_env')
                ? `${fieldId('s3-keys')}-error`
                : undefined
            "
          />
        </div>
        <p
          v-if="error('s3.access_key_env') || error('s3.secret_key_env')"
          :id="`${fieldId('s3-keys')}-error`"
          class="field__error field--wide"
          role="alert"
        >
          {{ error("s3.access_key_env") || error("s3.secret_key_env") }}
        </p>
      </div>
    </div>

    <div class="serviceForm__grid endpointFields__tunnel">
      <h3 class="serviceForm__subhead field--wide">{{ t("service.form.tunnelSection") }}</h3>
      <div class="check field--wide">
        <input
          :id="fieldId('tunnel-enabled')"
          v-model="endpoint.tunnel_enabled"
          type="checkbox"
        />
        <label :for="fieldId('tunnel-enabled')">{{ t("service.form.tunnelEnabled") }}</label>
        <FieldHelp
          :field="t('service.form.tunnelEnabled')"
          :help="t('service.form.help.tunnelEnabled')"
        />
        <p class="field__hint serviceForm__checkHint">{{ t("service.form.tunnelHint") }}</p>
      </div>

      <div v-if="endpoint.tunnel_enabled" class="field">
        <FieldLabel
          :html-for="fieldId('tunnel-name')"
          :text="t('service.form.tunnelName')"
          :field="t('service.form.tunnelName')"
          :help="t('service.form.help.tunnelName')"
        />
        <input
          :id="fieldId('tunnel-name')"
          v-model="endpoint.tunnel_name"
          class="field__input mono"
          type="text"
          maxlength="63"
          autocomplete="off"
          spellcheck="false"
          :placeholder="resolvedTunnelName"
          :aria-invalid="Boolean(error('tunnel_name'))"
          :aria-describedby="
            error('tunnel_name') ? `${fieldId('tunnel-name')}-error` : undefined
          "
        />
        <p v-if="resolvedTunnelName" class="field__hint">
          {{ t("service.form.tunnelNameHint", { name: resolvedTunnelName }) }}
        </p>
        <p
          v-if="error('tunnel_name')"
          :id="`${fieldId('tunnel-name')}-error`"
          class="field__error"
          role="alert"
        >
          {{ error("tunnel_name") }}
        </p>
      </div>

      <div v-if="endpoint.tunnel_enabled && !managed" class="field">
        <FieldLabel
          :html-for="fieldId('tunnel-host')"
          :text="t('service.form.tunnelHost')"
          :field="t('service.form.tunnelHost')"
          :help="t('service.form.help.tunnelHost')"
        />
        <input
          :id="fieldId('tunnel-host')"
          v-model="endpoint.tunnel_host"
          class="field__input mono"
          type="text"
          maxlength="253"
          autocomplete="off"
          spellcheck="false"
          placeholder="host.docker.internal"
          :aria-invalid="Boolean(error('tunnel_host'))"
          :aria-describedby="
            error('tunnel_host') ? `${fieldId('tunnel-host')}-error` : undefined
          "
        />
        <p class="field__hint">{{ t("service.form.tunnelHostHint") }}</p>
        <p
          v-if="error('tunnel_host')"
          :id="`${fieldId('tunnel-host')}-error`"
          class="field__error"
          role="alert"
        >
          {{ error("tunnel_host") }}
        </p>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed } from "vue";
import { useI18n } from "vue-i18n";

import FieldHelp from "@/components/FieldHelp.vue";
import FieldLabel from "@/components/FieldLabel.vue";

const props = defineProps({
  endpoint: { type: Object, required: true },
  index: { type: Number, required: true },
  errors: { type: Object, default: () => ({}) },
  isDefault: { type: Boolean, default: false },
  serviceSlug: { type: String, default: "" },
  managed: { type: Boolean, default: false },
});

defineEmits(["prefix-input", "name-input"]);

const { t } = useI18n();

const resolvedTunnelName = computed(() => {
  const slug = String(props.serviceSlug || "").trim();
  const name = String(props.endpoint.name || "").trim();
  if (!slug || !name) return "";
  return name === "default" ? slug : `${slug}-${name}`;
});

function fieldId(suffix) {
  return `ep-${props.index}-${suffix}`;
}

function error(field) {
  return props.errors?.[`endpoints.${props.index}.${field}`] || "";
}

function isBlank(value) {
  return value === "" || value === null || value === undefined;
}

const localRateErrors = computed(() => {
  const result = {};
  const rpsRaw = props.endpoint.rate_limit_rps;
  const burstRaw = props.endpoint.rate_limit_burst;
  const rpsBlank = isBlank(rpsRaw);
  const burstBlank = isBlank(burstRaw);
  const rps = Number(rpsRaw);
  const burst = Number(burstRaw);

  if (!rpsBlank && (!Number.isInteger(rps) || rps < 0)) {
    result.rate_limit_rps = t("service.form.errors.rateLimitRps");
  }

  if (!burstBlank) {
    if (!Number.isInteger(burst) || burst < 1) {
      result.rate_limit_burst = t("service.form.errors.rateLimitBurst");
    } else if (rpsBlank) {
      result.rate_limit_burst = t("service.form.errors.rateLimitBurstNoRps");
    } else if (rps === 0) {
      result.rate_limit_burst = t("service.form.errors.rateLimitBurstDisabled");
    } else if (Number.isInteger(rps) && rps > 0 && burst < rps) {
      result.rate_limit_burst = t("service.form.errors.rateLimitBurstTooSmall");
    }
  }

  return result;
});

function fieldError(field) {
  return error(field) || localRateErrors.value[field] || "";
}

function onKindChange() {
  const endpoint = props.endpoint;
  if (endpoint.kind === "ws") {
    endpoint.profile = "stream";
  } else if (endpoint.kind === "http") {
    if (!endpoint.profile) endpoint.profile = "default";
  } else if (endpoint.kind === "s3") {
    endpoint.profile = "";
    endpoint.app_subpath = false;
  } else if (endpoint.kind === "tcp") {
    endpoint.profile = "";
    endpoint.app_subpath = false;
    endpoint.strip_prefix = false;
    endpoint.login = false;
    endpoint.allow_all_authenticated = false;
  }
}

function onAppSubpathChange(event) {
  const endpoint = props.endpoint;
  const enabled = Boolean(event?.target?.checked);
  endpoint.app_subpath = enabled;
  if (enabled) endpoint.strip_prefix = true;
}
</script>

<style scoped lang="scss">
.endpointFields {
  display: flex;
  flex-direction: column;
  gap: 0;
}

.serviceForm__grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px 16px;
}

.endpointFields__label {
  margin: 2px 0 -4px;
  color: var(--ink-3);
  font-size: 10.5px;
  font-weight: 500;
  letter-spacing: 0.06em;
  text-transform: uppercase;
}

.serviceForm__s3 {
  margin-top: 16px;
  padding-top: 14px;
  border-top: 1px solid var(--line);
}

.serviceForm__subhead {
  margin-bottom: 10px;
  font-size: 12px;
  font-weight: 600;
}

.endpointFields__tunnel {
  margin-top: 16px;
  padding-top: 14px;
  border-top: 1px solid var(--line);
}

.endpointFields__rateLimit {
  margin-top: 16px;
  padding-top: 14px;
  border-top: 1px solid var(--line);
}

.endpointFields__rateHint {
  margin-bottom: 10px;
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
