<template>
  <div v-if="loading && !detailReady" class="detailState">
    <AppSpinner :label="t('service.loading')" />
  </div>

  <InlineError
    v-else-if="error"
    :title="t('service.loadError')"
    :message="error"
    :retry-label="t('common.retry')"
    @retry="load"
  />

  <EmptyState
    v-else-if="notFound || !service"
    :title="t('service.notFound')"
    :description="t('service.notFoundHint')"
  >
    <RouterLink to="/services" class="backLink">{{ t("service.backToServices") }}</RouterLink>
  </EmptyState>

  <template v-else>
    <div class="detailBackRow">
      <RouterLink to="/services" class="backLink">
        <ArrowLeft :size="14" :stroke-width="1.8" aria-hidden="true" />
        {{ t("service.backToServices") }}
      </RouterLink>
    </div>

    <PageHeader
      :eyebrow="t('service.eyebrow')"
      :title="service.name"
      :description="headerDescription"
    >
      <template #actions>
        <AppButton v-if="auth.isAdmin" @click="editOpen = true">
          <Pencil :size="14" :stroke-width="1.8" aria-hidden="true" />
          {{ t("service.edit") }}
        </AppButton>
        <AppButton
          v-if="auth.isOperator && isManaged"
          variant="primary"
          :disabled="Boolean(actionBusy)"
          @click="runAction('deploy')"
        >
          {{ actionBusy === "deploy" ? t("service.deploy.deploying") : t("service.deploy.deploy") }}
        </AppButton>
        <AppButton
          v-if="auth.isOperator && isManaged"
          :disabled="Boolean(actionBusy)"
          @click="runAction('start')"
        >
          {{ actionBusy === "start" ? t("service.deploy.starting") : t("service.deploy.start") }}
        </AppButton>
        <AppButton
          v-if="auth.isOperator && isManaged"
          :disabled="Boolean(actionBusy)"
          @click="runAction('stop')"
        >
          {{ actionBusy === "stop" ? t("service.deploy.stopping") : t("service.deploy.stop") }}
        </AppButton>
        <AppButton
          v-if="auth.isOperator && isManaged"
          :disabled="Boolean(actionBusy)"
          @click="runAction('restart')"
        >
          {{ actionBusy === "restart" ? t("service.deploy.restarting") : t("service.deploy.restart") }}
        </AppButton>
        <AppButton
          v-if="auth.isAdmin"
          variant="primary"
          :disabled="Boolean(gatewayBusy)"
          @click="applyRoutes"
        >
          {{ gatewayBusy === "apply" ? t("services.gateway.applying") : t("service.applyRoutes") }}
        </AppButton>
        <AppButton v-if="auth.isAdmin" variant="danger" @click="deleteOpen = true">
          <Trash2 :size="14" :stroke-width="1.8" aria-hidden="true" />
          {{ t("service.danger.action") }}
        </AppButton>
      </template>
    </PageHeader>

    <div v-if="!isManaged" class="unmanagedNotice" role="status">
      <strong>{{ t("service.unmanaged") }}</strong>
      <span>{{ t("service.unmanagedNotice") }}</span>
    </div>

    <div v-if="needsApply" class="applyBanner" role="status">
      <span class="applyBanner__text">{{ t("service.applyPending") }}</span>
      <AppButton
        v-if="auth.isAdmin"
        variant="primary"
        size="sm"
        :disabled="Boolean(gatewayBusy)"
        @click="applyRoutes"
      >
        {{ gatewayBusy === "apply" ? t("services.gateway.applying") : t("service.applyRoutes") }}
      </AppButton>
    </div>

    <Panel flush class="identityPanel">
      <div class="identity">
        <StatusDot
          v-if="isManaged"
          :tone="statusTone(state)"
          :label="t(statusKey(state))"
        />
        <span v-else class="chip identity__mode">{{ t("service.unmanaged") }}</span>
        <dl class="identity__facts">
          <div class="identity__fact">
            <dt>{{ t("service.route.prefix") }}</dt>
            <dd class="mono">{{ service.route?.prefix || t("common.none") }}</dd>
          </div>
          <div class="identity__fact">
            <dt>{{ t("service.image") }}</dt>
            <dd class="mono">{{ service.image || t("service.notManaged") }}</dd>
          </div>
          <div class="identity__fact">
            <dt>{{ t("service.container") }}</dt>
            <dd class="mono">{{ service.container_name || t("service.notManaged") }}</dd>
          </div>
          <div class="identity__fact">
            <dt>{{ t("service.version") }}</dt>
            <dd class="mono">{{ t("service.versionValue", { version: service.version }) }}</dd>
          </div>
        </dl>
      </div>
    </Panel>

    <AppTabs v-model="tab" :items="tabs" class="tabs" data-tour="service-tabs" />

    <Panel v-if="tab === 'overview'" :title="t('service.overviewTab')">
      <p v-if="service.description" class="overviewDescription">{{ service.description }}</p>
      <p v-else class="overviewDescription overviewDescription--muted">
        {{ t("service.overview.noDescription") }}
      </p>

      <h3 class="sectionHead">{{ t("service.overview.general") }}</h3>
      <dl class="defs">
        <div class="defs__row">
          <dt>{{ t("service.slug") }}</dt>
          <dd class="mono">{{ service.slug }}</dd>
        </div>
        <div class="defs__row">
          <dt>{{ t("service.mode") }}</dt>
          <dd>{{ isManaged ? t("service.managed") : t("service.unmanaged") }}</dd>
        </div>
        <div class="defs__row">
          <dt>{{ t("service.image") }}</dt>
          <dd class="mono">{{ service.image || t("service.notManaged") }}</dd>
        </div>
        <div class="defs__row">
          <dt>{{ t("service.internalPort") }}</dt>
          <dd class="mono">{{ service.internal_port }}</dd>
        </div>
        <div class="defs__row">
          <dt>{{ t("service.container") }}</dt>
          <dd class="mono">{{ service.container_name || t("service.notManaged") }}</dd>
        </div>
        <div class="defs__row">
          <dt>{{ t("service.deployPath") }}</dt>
          <dd class="mono">{{ service.deploy_path || t("service.notManaged") }}</dd>
        </div>
        <div class="defs__row">
          <dt>{{ t("service.restartPolicy") }}</dt>
          <dd class="mono">{{ isManaged ? service.restart_policy : t("service.notManaged") }}</dd>
        </div>
        <div class="defs__row">
          <dt>{{ t("service.enabled") }}</dt>
          <dd>{{ yesNo(service.enabled) }}</dd>
        </div>
        <div class="defs__row">
          <dt>{{ t("service.tcpTunnel") }}</dt>
          <dd>{{ yesNo(service.tunnel_enabled) }}</dd>
        </div>
        <div class="defs__row">
          <dt>{{ t("service.updated") }}</dt>
          <dd>{{ formatDate(service.updated_at, locale) }}</dd>
        </div>
        <div class="defs__row">
          <dt>{{ t("service.created") }}</dt>
          <dd>{{ formatDate(service.created_at, locale) }}</dd>
        </div>
      </dl>

      <h3 class="sectionHead">{{ t("service.overview.routeSummary") }}</h3>
      <dl class="defs">
        <div class="defs__row">
          <dt>{{ t("service.route.prefix") }}</dt>
          <dd class="mono">{{ service.route?.prefix || t("common.none") }}</dd>
        </div>
        <div class="defs__row">
          <dt>{{ t("service.route.kind") }}</dt>
          <dd>{{ kindLabel }}</dd>
        </div>
        <div class="defs__row">
          <dt>{{ t("service.route.upstream") }}</dt>
          <dd class="mono">{{ upstream || t("common.none") }}</dd>
        </div>
        <div class="defs__row">
          <dt>{{ t("service.route.login") }}</dt>
          <dd>{{ yesNo(service.route?.login) }}</dd>
        </div>
        <div class="defs__row">
          <dt>{{ t("service.route.roles") }}</dt>
          <dd class="mono">{{ joinRoles(service.route?.roles) }}</dd>
        </div>
        <div class="defs__row">
          <dt>{{ t("service.route.writeRoles") }}</dt>
          <dd class="mono">{{ joinRoles(service.route?.write_roles) }}</dd>
        </div>
      </dl>

      <h3 class="sectionHead">{{ t("service.overview.serviceRoles") }}</h3>
      <p v-if="service.service_roles?.length" class="roleChips">
        <span v-for="role in service.service_roles" :key="role" class="chip mono">{{ role }}</span>
      </p>
      <p v-else class="overviewDescription--muted">{{ t("common.none") }}</p>
    </Panel>

    <Panel v-else-if="tab === 'endpoints'" :title="t('service.endpointsTab')">
      <template v-if="auth.isAdmin" #actions>
        <AppButton size="sm" @click="editOpen = true">{{ t("service.endpoints.edit") }}</AppButton>
      </template>

      <div v-if="endpoints.length" class="endpointsList">
        <section
          v-for="(endpoint, index) in endpoints"
          :key="endpoint.id || `${endpoint.name}-${index}`"
          class="endpointBlock"
        >
          <header class="endpointBlock__head">
            <div class="endpointBlock__identity">
              <h3 class="endpointBlock__title mono">{{ endpoint.name }}</h3>
              <span v-if="endpoint.name === 'default'" class="chip">
                {{ t("service.endpoints.default") }}
              </span>
            </div>
            <span class="endpointBlock__kind">{{ kindLabelFor(endpoint.kind) }}</span>
          </header>

          <dl class="defs">
            <div class="defs__row">
              <dt>{{ t("service.endpoints.port") }}</dt>
              <dd class="mono">{{ endpoint.internal_port }}</dd>
            </div>
            <div class="defs__row">
              <dt>{{ t("service.route.prefix") }}</dt>
              <dd class="mono">{{ endpoint.prefix || t("common.none") }}</dd>
            </div>
            <div class="defs__row">
              <dt>{{ t("service.route.kind") }}</dt>
              <dd>{{ kindLabelFor(endpoint.kind) }}</dd>
            </div>
            <div v-if="endpoint.kind !== 's3'" class="defs__row">
              <dt>{{ t("service.route.upstream") }}</dt>
              <dd class="mono">{{ endpoint.upstream || t("common.none") }}</dd>
            </div>
            <div v-if="endpoint.ws_upstream" class="defs__row">
              <dt>{{ t("service.route.wsUpstream") }}</dt>
              <dd class="mono">{{ endpoint.ws_upstream }}</dd>
            </div>
            <div v-if="endpoint.profile" class="defs__row">
              <dt>{{ t("service.route.profile") }}</dt>
              <dd class="mono">{{ endpoint.profile }}</dd>
            </div>
            <div class="defs__row">
              <dt>{{ t("service.route.stripPrefix") }}</dt>
              <dd>{{ yesNo(endpoint.strip_prefix) }}</dd>
            </div>
            <div v-if="endpoint.app_subpath" class="defs__row">
              <dt>{{ t("service.route.appSubpath") }}</dt>
              <dd>{{ t("service.route.appSubpathStatus") }}</dd>
            </div>
            <div class="defs__row">
              <dt>{{ t("service.route.login") }}</dt>
              <dd>{{ yesNo(endpoint.login) }}</dd>
            </div>
            <div class="defs__row">
              <dt>{{ t("service.route.roles") }}</dt>
              <dd class="mono">{{ joinRoles(endpoint.roles) }}</dd>
            </div>
            <div class="defs__row">
              <dt>{{ t("service.route.writeRoles") }}</dt>
              <dd class="mono">{{ joinRoles(endpoint.write_roles) }}</dd>
            </div>
            <div class="defs__row">
              <dt>{{ t("service.route.allowAll") }}</dt>
              <dd>{{ yesNo(endpoint.allow_all_authenticated) }}</dd>
            </div>
            <div class="defs__row">
              <dt>{{ t("service.endpoints.rateLimit") }}</dt>
              <dd class="mono">{{ rateLimitRps(endpoint) }}</dd>
            </div>
            <div class="defs__row">
              <dt>{{ t("service.endpoints.rateLimitBurst") }}</dt>
              <dd class="mono">{{ rateLimitBurst(endpoint) }}</dd>
            </div>
            <div class="defs__row">
              <dt>{{ t("service.endpoints.tunnelEnabled") }}</dt>
              <dd>{{ yesNo(endpoint.tunnel_enabled) }}</dd>
            </div>
            <div v-if="endpoint.tunnel_enabled" class="defs__row">
              <dt>{{ t("service.endpoints.tunnelName") }}</dt>
              <dd class="mono">{{ endpoint.tunnel_name || t("common.none") }}</dd>
              <dt>{{ t("service.endpoints.tunnelHost") }}</dt>
              <dd class="mono">{{ endpoint.tunnel_host || t("common.none") }}</dd>
            </div>
            <template v-if="endpoint.s3">
              <div class="defs__row">
                <dt>{{ t("service.route.s3Endpoint") }}</dt>
                <dd class="mono">{{ endpoint.s3.endpoint }}</dd>
              </div>
              <div class="defs__row">
                <dt>{{ t("service.route.s3Bucket") }}</dt>
                <dd class="mono">{{ endpoint.s3.bucket }}</dd>
              </div>
              <div class="defs__row">
                <dt>{{ t("service.route.s3Signing") }}</dt>
                <dd>{{ yesNo(endpoint.s3.signing) }}</dd>
              </div>
              <div class="defs__row">
                <dt>{{ t("service.route.s3Presigned") }}</dt>
                <dd>{{ yesNo(endpoint.s3.presigned) }}</dd>
              </div>
              <div v-if="endpoint.s3.presigned" class="defs__row">
                <dt>{{ t("service.route.s3PresignedPassthrough") }}</dt>
                <dd>{{ yesNo(endpoint.s3.presigned_passthrough) }}</dd>
              </div>
              <div class="defs__row">
                <dt>{{ t("service.route.s3Region") }}</dt>
                <dd class="mono">{{ endpoint.s3.region }}</dd>
              </div>
              <div v-if="endpoint.s3.signing" class="defs__row">
                <dt>{{ t("service.route.s3AccessKeyEnv") }}</dt>
                <dd class="mono">{{ endpoint.s3.access_key_env }}</dd>
              </div>
              <div v-if="endpoint.s3.signing" class="defs__row">
                <dt>{{ t("service.route.s3SecretKeyEnv") }}</dt>
                <dd class="mono">{{ endpoint.s3.secret_key_env }}</dd>
              </div>
            </template>
          </dl>
        </section>
      </div>
      <p v-else class="overviewDescription overviewDescription--muted">
        {{ t("service.endpoints.empty") }}
      </p>

      <div v-if="auth.isAdmin" class="inlineActions">
        <p class="notice">{{ t("service.endpoints.applyHint") }}</p>
        <AppButton
          variant="primary"
          size="sm"
          :disabled="Boolean(gatewayBusy)"
          @click="applyRoutes"
        >
          {{ gatewayBusy === "apply" ? t("services.gateway.applying") : t("service.applyRoutes") }}
        </AppButton>
      </div>
    </Panel>

    <Panel v-else-if="tab === 'route'" :title="t('service.routeTab')">
      <template v-if="auth.isAdmin" #actions>
        <AppButton size="sm" @click="editOpen = true">{{ t("service.route.edit") }}</AppButton>
      </template>

      <dl class="defs defs--single">
        <div class="defs__row">
          <dt>{{ t("service.route.prefix") }}</dt>
          <dd class="mono">{{ service.route?.prefix || t("common.none") }}</dd>
        </div>
        <div class="defs__row">
          <dt>{{ t("service.route.kind") }}</dt>
          <dd>{{ kindLabel }}</dd>
        </div>
        <div class="defs__row">
          <dt>{{ t("service.route.upstream") }}</dt>
          <dd class="mono">{{ service.route?.upstream || t("common.none") }}</dd>
        </div>
        <div
          v-if="service.route?.kind === 'ws' || service.route?.ws_upstream"
          class="defs__row"
        >
          <dt>{{ t("service.route.wsUpstream") }}</dt>
          <dd class="mono">{{ service.route?.ws_upstream || t("common.none") }}</dd>
        </div>
        <div v-if="service.route?.profile" class="defs__row">
          <dt>{{ t("service.route.profile") }}</dt>
          <dd class="mono">{{ service.route.profile }}</dd>
        </div>
        <div class="defs__row">
          <dt>{{ t("service.route.stripPrefix") }}</dt>
          <dd>{{ yesNo(service.route?.strip_prefix) }}</dd>
        </div>
        <div v-if="service.route?.app_subpath" class="defs__row">
          <dt>{{ t("service.route.appSubpath") }}</dt>
          <dd>{{ t("service.route.appSubpathStatus") }}</dd>
        </div>
        <div class="defs__row">
          <dt>{{ t("service.route.login") }}</dt>
          <dd>{{ yesNo(service.route?.login) }}</dd>
        </div>
        <div class="defs__row">
          <dt>{{ t("service.route.roles") }}</dt>
          <dd class="mono">{{ joinRoles(service.route?.roles) }}</dd>
        </div>
        <div class="defs__row">
          <dt>{{ t("service.route.writeRoles") }}</dt>
          <dd class="mono">{{ joinRoles(service.route?.write_roles) }}</dd>
        </div>
        <div class="defs__row">
          <dt>{{ t("service.route.allowAll") }}</dt>
          <dd>{{ yesNo(service.route?.allow_all_authenticated) }}</dd>
        </div>
        <template v-if="service.route?.s3">
          <div class="defs__row">
            <dt>{{ t("service.route.s3Endpoint") }}</dt>
            <dd class="mono">{{ service.route.s3.endpoint }}</dd>
          </div>
          <div class="defs__row">
            <dt>{{ t("service.route.s3Bucket") }}</dt>
            <dd class="mono">{{ service.route.s3.bucket }}</dd>
          </div>
          <div class="defs__row">
            <dt>{{ t("service.route.s3Signing") }}</dt>
            <dd>{{ yesNo(service.route.s3.signing) }}</dd>
          </div>
          <div class="defs__row">
            <dt>{{ t("service.route.s3Presigned") }}</dt>
            <dd>{{ yesNo(service.route.s3.presigned) }}</dd>
          </div>
          <div v-if="service.route.s3.presigned" class="defs__row">
            <dt>{{ t("service.route.s3PresignedPassthrough") }}</dt>
            <dd>{{ yesNo(service.route.s3.presigned_passthrough) }}</dd>
          </div>
          <div class="defs__row">
            <dt>{{ t("service.route.s3Region") }}</dt>
            <dd class="mono">{{ service.route.s3.region }}</dd>
          </div>
          <div v-if="service.route.s3.signing" class="defs__row">
            <dt>{{ t("service.route.s3AccessKeyEnv") }}</dt>
            <dd class="mono">{{ service.route.s3.access_key_env }}</dd>
          </div>
          <div v-if="service.route.s3.signing" class="defs__row">
            <dt>{{ t("service.route.s3SecretKeyEnv") }}</dt>
            <dd class="mono">{{ service.route.s3.secret_key_env }}</dd>
          </div>
        </template>
      </dl>

      <p v-if="service.route?.app_subpath" class="routeHint">
        {{ t("service.route.appSubpathDescription") }}
      </p>

      <div v-if="auth.isAdmin" class="inlineActions">
        <p class="notice">{{ t("service.route.applyHint") }}</p>
        <AppButton
          variant="primary"
          size="sm"
          :disabled="Boolean(gatewayBusy)"
          @click="applyRoutes"
        >
          {{ gatewayBusy === "apply" ? t("services.gateway.applying") : t("service.applyRoutes") }}
        </AppButton>
      </div>
    </Panel>

    <Panel v-else-if="tab === 'environment'" :title="t('service.environmentTab')" flush>
      <p v-if="isStackBacked" class="notice deployHelp">
        {{ t("service.environment.stackNotice", { slug: service.slug }) }}
      </p>
      <table class="envTable">
        <thead>
          <tr>
            <th scope="col">{{ t("service.environment.key") }}</th>
            <th scope="col">{{ t("service.environment.value") }}</th>
            <th scope="col">{{ t("service.environment.type") }}</th>
            <th scope="col">{{ t("service.environment.updated") }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="variable in environment" :key="variable.key">
            <td class="mono">{{ variable.key }}</td>
            <td class="mono">{{ envValue(variable) }}</td>
            <td>
              <span class="chip">
                {{ variable.is_secret ? t("service.environment.secret") : t("service.environment.plain") }}
              </span>
            </td>
            <td>{{ formatDate(variable.updated_at, locale) }}</td>
          </tr>
        </tbody>
      </table>
      <p v-if="!environment.length" class="envEmpty">{{ t("service.environment.empty") }}</p>

      <div v-if="auth.isAdmin" class="envEditor">
        <div class="envEditor__head">
          <h3 class="sectionHead">{{ t("service.environment.editorTitle") }}</h3>
          <AppButton size="sm" type="button" @click="addEnvRow">
            {{ t("service.environment.add") }}
          </AppButton>
        </div>
        <p class="field__hint">{{ t("service.environment.editorHint") }}</p>

        <InlineError
          v-if="envError"
          class="envEditor__error"
          :title="t('service.environment.saveError')"
          :message="envError"
        />

        <div v-if="envRows.length" class="envRows">
          <div v-for="(row, index) in envRows" :key="row.rowId" class="envRow">
            <div class="field">
              <label class="field__label" :for="`env-key-${row.rowId}`">
                {{ t("service.environment.key") }}
              </label>
              <input
                :id="`env-key-${row.rowId}`"
                v-model="row.key"
                class="field__input mono"
                type="text"
                maxlength="128"
                spellcheck="false"
                :aria-invalid="Boolean(envErrors[index]?.key)"
              />
              <p v-if="envErrors[index]?.key" class="field__error" role="alert">
                {{ envErrors[index].key }}
              </p>
            </div>
            <div class="field">
              <label class="field__label" :for="`env-value-${row.rowId}`">
                {{ t("service.environment.value") }}
              </label>
              <input
                :id="`env-value-${row.rowId}`"
                v-model="row.value"
                class="field__input mono"
                type="text"
                autocomplete="off"
                spellcheck="false"
                :placeholder="row.existingSecret ? t('service.environment.masked') : ''"
                :aria-invalid="Boolean(envErrors[index]?.value)"
              />
              <p v-if="envErrors[index]?.value" class="field__error" role="alert">
                {{ envErrors[index].value }}
              </p>
              <p v-if="row.existingSecret && row.is_secret" class="field__hint">
                {{ t("service.environment.secretHint") }}
              </p>
            </div>
            <label class="check envRow__secret">
              <input v-model="row.is_secret" type="checkbox" />
              <span>{{ t("service.environment.secret") }}</span>
            </label>
            <AppButton
              variant="ghost"
              size="sm"
              type="button"
              :aria-label="t('service.environment.removeAria', { key: row.key || index + 1 })"
              @click="removeEnvRow(index)"
            >
              <Trash2 :size="13" :stroke-width="1.8" aria-hidden="true" />
              {{ t("service.environment.remove") }}
            </AppButton>
          </div>
        </div>
        <p v-else class="field__hint">{{ t("service.environment.editorEmpty") }}</p>

        <div class="envEditor__actions">
          <AppButton
            variant="primary"
            size="sm"
            type="button"
            :disabled="envSaving"
            @click="saveEnv"
          >
            {{ envSaving ? t("service.environment.saving") : t("service.environment.save") }}
          </AppButton>
        </div>
      </div>
    </Panel>

    <Panel v-else-if="tab === 'deploy' && isManaged" :title="t('service.deployTab')">
      <template #actions>
        <AppButton size="sm" :disabled="statusLoading" @click="refreshStatus">
          {{ statusLoading ? t("service.deploy.refreshing") : t("service.deploy.refreshStatus") }}
        </AppButton>
      </template>

      <p class="notice deployHelp">{{ t("service.deploy.applyContainerHelp") }}</p>

      <div class="deployHead">
        <StatusDot :tone="statusTone(state)" :label="t(statusKey(state))" />
        <div v-if="auth.isOperator" class="deployHead__actions">
          <AppButton :disabled="Boolean(actionBusy)" @click="runAction('deploy')">
            {{ actionBusy === "deploy" ? t("service.deploy.deploying") : t("service.deploy.deploy") }}
          </AppButton>
          <AppButton :disabled="Boolean(actionBusy)" @click="runAction('start')">
            {{ actionBusy === "start" ? t("service.deploy.starting") : t("service.deploy.start") }}
          </AppButton>
          <AppButton :disabled="Boolean(actionBusy)" @click="runAction('stop')">
            {{ actionBusy === "stop" ? t("service.deploy.stopping") : t("service.deploy.stop") }}
          </AppButton>
          <AppButton :disabled="Boolean(actionBusy)" @click="runAction('restart')">
            {{ actionBusy === "restart" ? t("service.deploy.restarting") : t("service.deploy.restart") }}
          </AppButton>
        </div>
      </div>

      <dl class="defs defs--single deployDefs">
        <div class="defs__row">
          <dt>{{ t("service.deploy.project") }}</dt>
          <dd class="mono">{{ status?.project || t("common.none") }}</dd>
        </div>
        <div class="defs__row">
          <dt>{{ t("service.deploy.composeFile") }}</dt>
          <dd class="mono">{{ status?.compose_file || t("common.none") }}</dd>
        </div>
        <div class="defs__row">
          <dt>{{ t("service.deploy.deployed") }}</dt>
          <dd>{{ yesNo(Boolean(status?.deployed)) }}</dd>
        </div>
        <div v-if="status?.detail" class="defs__row">
          <dt>{{ t("service.deploy.statusDetail") }}</dt>
          <dd class="mono">{{ status.detail }}</dd>
        </div>
      </dl>

      <InlineError
        v-if="actionError"
        class="deployBlock"
        :title="t('service.deploy.actionError')"
        :message="actionError"
      />

      <div v-if="actionOutput" class="deployBlock">
        <h3 class="logsHead">{{ t("service.deploy.output") }}</h3>
        <LogOutput :text="actionOutput" />
      </div>

      <h3 class="logsHead">{{ t("service.deploy.containers") }}</h3>
      <div v-if="containers.length" class="containerWrap">
        <table class="containerTable">
          <thead>
            <tr>
              <th scope="col">{{ t("service.deploy.containerName") }}</th>
              <th scope="col">{{ t("service.deploy.containerState") }}</th>
              <th scope="col">{{ t("service.deploy.containerStatus") }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(container, index) in containers" :key="container.Id || container.id || index">
              <td class="mono">{{ containerName(container) }}</td>
              <td>{{ containerState(container) }}</td>
              <td class="mono">{{ containerStatus(container) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-else class="deployMuted">{{ t("service.deploy.noContainers") }}</p>

      <div class="logsSection">
        <div class="logsHead logsHead--row">
          <span>{{ t("service.deploy.logs") }}</span>
          <AppButton
            v-if="auth.isOperator"
            size="sm"
            :disabled="logsLoading"
            @click="loadLogs"
          >
            {{ logsLoading ? t("service.deploy.loadingLogs") : t("service.deploy.loadLogs") }}
          </AppButton>
        </div>
        <InlineError
          v-if="logsError"
          :title="t('service.deploy.logsError')"
          :message="logsError"
        />
        <LogOutput v-if="logs" :text="logs" />
        <p v-else class="deployMuted">{{ t("service.deploy.logsEmpty") }}</p>
      </div>
    </Panel>

    <Panel v-else-if="tab === 'danger'">
      <p class="dangerTitle">{{ t("service.danger.title") }}</p>
      <p class="dangerBody">{{ t("service.danger.body") }}</p>
      <AppButton v-if="auth.isAdmin" variant="danger" @click="deleteOpen = true">
        {{ t("service.danger.action") }}
      </AppButton>
    </Panel>
  </template>

  <ServiceForm v-model:open="editOpen" :service="service" @saved="onSaved" />

  <AppDialog
    v-model="deleteOpen"
    :title="t('service.danger.title')"
    :close-label="t('common.close')"
  >
    <p class="deleteConfirm">
      {{ t("service.danger.confirm", { name: service?.name || service?.slug || "" }) }}
    </p>
    <InlineError
      v-if="deleteError"
      class="deleteError"
      :title="t('service.danger.errorTitle')"
      :message="deleteError"
    />

    <template #footer>
      <AppButton variant="ghost" type="button" @click="deleteOpen = false">
        {{ t("service.danger.cancel") }}
      </AppButton>
      <AppButton variant="danger" type="button" :disabled="deleting" @click="deleteService">
        {{ deleting ? t("service.danger.deleting") : t("service.danger.confirmAction") }}
      </AppButton>
    </template>
  </AppDialog>
</template>

<script setup>
import { ArrowLeft, Pencil, Trash2 } from "@lucide/vue";
import { computed, ref, watch } from "vue";
import { useI18n } from "vue-i18n";
import { RouterLink, useRoute, useRouter } from "vue-router";

import { normalizeError } from "@/api/http";
import AppButton from "@/components/AppButton.vue";
import AppDialog from "@/components/AppDialog.vue";
import AppSpinner from "@/components/AppSpinner.vue";
import AppTabs from "@/components/AppTabs.vue";
import EmptyState from "@/components/EmptyState.vue";
import InlineError from "@/components/InlineError.vue";
import LogOutput from "@/components/LogOutput.vue";
import PageHeader from "@/components/PageHeader.vue";
import Panel from "@/components/Panel.vue";
import ServiceForm from "@/components/ServiceForm.vue";
import StatusDot from "@/components/StatusDot.vue";
import { useAuthStore } from "@/stores/auth";
import { useServicesStore } from "@/stores/services";
import { useUiStore } from "@/stores/ui";
import {
  defaultServiceEndpoint,
  endpointRateLimit,
  serviceEndpoints,
} from "@/utils/endpoints";
import { formatDate, statusKey, statusTone } from "@/utils/format";

const { t, locale } = useI18n();
const route = useRoute();
const router = useRouter();
const auth = useAuthStore();
const store = useServicesStore();
const ui = useUiStore();

const slug = computed(() => String(route.params.slug || ""));
const tab = ref("overview");
const loading = ref(false);
const detailReady = ref(false);
const error = ref("");
const notFound = ref(false);

const actionBusy = ref("");
const actionOutput = ref("");
const actionError = ref("");
const statusLoading = ref(false);
const logsLoading = ref(false);
const logsError = ref("");

const editOpen = ref(false);
const gatewayBusy = ref("");
const deleteOpen = ref(false);
const deleting = ref(false);
const deleteError = ref("");

const envRows = ref([]);
const envErrors = ref({});
const envError = ref("");
const envSaving = ref(false);
let envSequence = 0;

function isManagedService(value) {
  if (!value) return false;
  return value.managed ?? Boolean(value.image);
}

const service = computed(() => {
  const current = store.detail;
  if (current?.slug === slug.value) return current;
  return store.services.find((item) => item.slug === slug.value) || null;
});

const isManaged = computed(() => isManagedService(service.value));
const isStackBacked = computed(() => Boolean(service.value?.stack_service));
const environment = computed(() => service.value?.env || []);

const status = computed(() => {
  if (!isManaged.value) return null;
  const id = service.value?.id;
  return id == null ? null : store.statuses[id] || null;
});

const needsApply = computed(() => store.routesDirty);

const state = computed(() => status.value?.state || (service.value?.enabled ? "unknown" : "stopped"));

const containers = computed(() =>
  Array.isArray(status.value?.containers) ? status.value.containers : [],
);

const logs = computed(() => {
  const id = service.value?.id;
  return id == null ? "" : store.logs[id] || "";
});

const KIND_KEYS = {
  http: "services.kindHttp",
  ws: "services.kindWs",
  s3: "services.kindS3",
  tcp: "services.kindTcp",
};

const endpoints = computed(() => serviceEndpoints(service.value));
const defaultEndpoint = computed(() => defaultServiceEndpoint(service.value));

function kindLabelFor(kind) {
  return t(KIND_KEYS[kind] || "services.kindHttp");
}

const kindLabel = computed(() => kindLabelFor(defaultEndpoint.value?.kind));

const headerDescription = computed(() => {
  const prefix = service.value?.route?.prefix || t("common.none");
  const mode = isManaged.value ? t("service.managed") : t("service.unmanaged");
  return `${prefix} - ${kindLabel.value} · ${mode}`;
});

const upstream = computed(() => {
  const current = defaultEndpoint.value;
  if (!current) return "";
  return current.s3?.endpoint || current.ws_upstream || current.upstream || "";
});

const tabs = computed(() => {
  const items = [
    { key: "overview", label: t("service.overviewTab"), tour: "service-tab-overview" },
    { key: "endpoints", label: t("service.endpointsTab"), tour: "service-tab-endpoints" },
    { key: "route", label: t("service.routeTab"), tour: "service-tab-route" },
    {
      key: "environment",
      label: t("service.environmentTab"),
      tour: "service-tab-environment",
    },
  ];
  if (isManaged.value) {
    items.push({ key: "deploy", label: t("service.deployTab"), tour: "service-tab-deploy" });
  }
  if (auth.isAdmin) {
    items.push({ key: "danger", label: t("service.dangerTab"), tour: "service-tab-danger" });
  }
  return items;
});

function yesNo(value) {
  return t(value ? "common.yes" : "common.no");
}

function joinRoles(roles) {
  return Array.isArray(roles) && roles.length ? roles.join(", ") : t("common.none");
}

function rateLimitRps(endpoint) {
  const { rps } = endpointRateLimit(endpoint);
  if (rps == null) return t("service.endpoints.rateLimitInherit");
  if (rps === 0) return t("service.endpoints.rateLimitDisabled");
  return t("service.endpoints.rateLimitRpsValue", { value: rps });
}

function rateLimitBurst(endpoint) {
  const { rps, burst } = endpointRateLimit(endpoint);
  if (rps == null) return t("service.endpoints.rateLimitInherit");
  if (rps === 0) return t("service.endpoints.rateLimitDisabled");
  if (burst == null) {
    return t("service.endpoints.rateLimitBurstDefault", { value: rps });
  }
  return String(burst);
}

function envValue(variable) {
  if (!variable?.is_secret) return variable?.value ?? "";
  return variable.value_set ? t("service.environment.masked") : t("service.environment.notSet");
}

function containerName(container) {
  return container.Name || container.name || container.Service || container.service || t("common.none");
}

function containerState(container) {
  return container.State || container.state || container.Status || container.status || t("status.unknown");
}

function containerStatus(container) {
  return container.Status || container.status || container.State || container.state || "";
}

async function load() {
  if (!slug.value) {
    notFound.value = true;
    return;
  }

  loading.value = true;
  detailReady.value = false;
  error.value = "";
  notFound.value = false;
  actionOutput.value = "";
  actionError.value = "";
  logsError.value = "";

  try {
    if (!store.services.length) await store.loadServices();
    let found = store.services.find((item) => item.slug === slug.value);
    if (!found) {
      await store.loadServices();
      found = store.services.find((item) => item.slug === slug.value);
    }
    if (!found) {
      notFound.value = true;
      return;
    }

    const detailRequest = store.loadDetail(found.id);
    if (isManagedService(found)) {
      await Promise.all([detailRequest, store.loadStatus(found.id)]);
    } else {
      await detailRequest;
    }
    detailReady.value = true;
  } catch (err) {
    const normalized = normalizeError(err);
    if (normalized.status === 404 || normalized.code === "service_not_found") {
      notFound.value = true;
    } else {
      error.value = normalized.message;
    }
  } finally {
    loading.value = false;
  }
}

function resetEnvRows() {
  envRows.value = environment.value.map((variable) => ({
    rowId: ++envSequence,
    key: variable.key,
    value: variable.is_secret ? "" : variable.value ?? "",
    is_secret: Boolean(variable.is_secret),
    existingSecret: Boolean(variable.is_secret),
  }));
  envErrors.value = {};
  envError.value = "";
}

watch(
  slug,
  (current) => {
    if (!current) {
      notFound.value = true;
      return;
    }
    load();
  },
  { immediate: true },
);

watch(
  [environment, () => service.value?.version],
  () => {
    resetEnvRows();
  },
  { immediate: true },
);

watch(deleteOpen, (isOpen) => {
  if (isOpen) deleteError.value = "";
});

watch(isManaged, (managed) => {
  if (!managed && tab.value === "deploy") tab.value = "overview";
});

async function onSaved(saved) {
  if (!saved?.id || !isManagedService(saved)) return;
  await store.loadStatus(saved.id).catch(() => {});
}

async function runAction(action) {
  const current = service.value;
  if (!current || actionBusy.value || !isManaged.value) return;

  tab.value = "deploy";
  actionBusy.value = action;
  actionError.value = "";
  actionOutput.value = "";

  try {
    const result = await store[action](current.id);
    actionOutput.value = result?.output || "";
    ui.notify(t(`service.deploy.${action}Success`), "info");
    await store.loadStatus(current.id).catch(() => {});
  } catch (err) {
    const normalized = normalizeError(err);
    actionError.value = normalized.message;
    actionOutput.value = normalized.payload?.output || "";
  } finally {
    actionBusy.value = "";
  }
}

async function refreshStatus() {
  if (!service.value || !isManaged.value || statusLoading.value) return;
  statusLoading.value = true;
  try {
    await store.loadStatus(service.value.id);
  } catch (err) {
    ui.notify(normalizeError(err).message, "error", 10000);
  } finally {
    statusLoading.value = false;
  }
}

async function loadLogs() {
  if (!service.value || !isManaged.value || logsLoading.value) return;
  logsLoading.value = true;
  logsError.value = "";
  try {
    await store.loadLogs(service.value.id);
  } catch (err) {
    logsError.value = normalizeError(err).message;
  } finally {
    logsLoading.value = false;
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
        result.output || t("common.none"),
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
      `${normalized.message} ${rolledBack} ${normalized.payload?.output || ""}`.trim(),
      "error",
      12000,
    );
  } finally {
    gatewayBusy.value = "";
  }
}

function addEnvRow() {
  envRows.value = [
    ...envRows.value,
    { rowId: ++envSequence, key: "", value: "", is_secret: false, existingSecret: false },
  ];
}

function removeEnvRow(index) {
  envRows.value = envRows.value.filter((_, position) => position !== index);
  envErrors.value = {};
}

async function saveEnv() {
  if (!service.value || envSaving.value) return;

  const nextErrors = {};
  const seen = new Set();
  const vars = [];

  envRows.value.forEach((row, index) => {
    const key = String(row.key || "").trim();
    const value = String(row.value ?? "");
    const isSecret = Boolean(row.is_secret);
    const keepExistingSecret = Boolean(row.existingSecret) && isSecret && !value;
    if (!key && !value && !isSecret) return;
    if (!key) {
      nextErrors[index] = { ...nextErrors[index], key: t("service.environment.errors.keyRequired") };
      return;
    }
    if (!/^[A-Za-z_][A-Za-z0-9_]*$/.test(key) || key.length > 128) {
      nextErrors[index] = { ...nextErrors[index], key: t("service.environment.errors.keyFormat") };
      return;
    }
    if (seen.has(key)) {
      nextErrors[index] = { ...nextErrors[index], key: t("service.environment.errors.duplicate") };
      return;
    }
    seen.add(key);
    if (keepExistingSecret) {
      vars.push({ key, value: null, is_secret: true });
      return;
    }
    if (!value && (isSecret || row.existingSecret)) {
      nextErrors[index] = {
        ...nextErrors[index],
        value: t("service.environment.errors.valueRequired"),
      };
      return;
    }
    if (/[\n\r\0]/.test(value) || value.length > 16384) {
      nextErrors[index] = { ...nextErrors[index], value: t("service.environment.errors.value") };
      return;
    }
    vars.push({ key, value, is_secret: isSecret });
  });

  envErrors.value = nextErrors;
  if (Object.keys(nextErrors).length) return;

  envSaving.value = true;
  envError.value = "";
  try {
    await store.replaceEnv(service.value.id, vars);
    if (!isManaged.value && !isStackBacked.value) {
      ui.notify(t("service.environment.savedUnmanaged"), "info");
      return;
    }
    try {
      if (isManaged.value) {
        await store.deploy(service.value.id);
        ui.notify(t("service.environment.savedManaged"), "info");
      } else {
        await store.applyStackEnv(service.value.id);
        ui.notify(t("service.environment.savedStack"), "info");
      }
    } catch (err) {
      const normalized = normalizeError(err);
      const output = normalized.payload?.output || "";
      envError.value = [
        t(
          isManaged.value
            ? "service.environment.applyError"
            : "service.environment.stackApplyError",
          { message: normalized.message },
        ),
        output,
      ]
        .filter(Boolean)
        .join(" ");
    }
  } catch (err) {
    envError.value = normalizeError(err).message;
  } finally {
    envSaving.value = false;
  }
}

async function deleteService() {
  const current = service.value;
  if (!current || deleting.value) return;

  deleting.value = true;
  deleteError.value = "";
  try {
    await store.remove(current.id, current.version);
    ui.notify(t("service.danger.deleted"), "info");
    deleteOpen.value = false;
    router.push("/services");
  } catch (err) {
    const normalized = normalizeError(err);
    const output = normalized.payload?.output || "";
    deleteError.value = output
      ? `${normalized.message} ${output}`
      : normalized.message;
  } finally {
    deleting.value = false;
  }
}
</script>

<style scoped lang="scss">
.detailState {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 180px;
  padding: 32px;
}

:deep(.pageHeader__actions) {
  flex-wrap: wrap;
  justify-content: flex-end;
}

.identityPanel {
  margin-bottom: 0;
}

.identity {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  gap: 18px;
  padding: 13px 16px;
}

.identity__facts {
  display: grid;
  flex: 1;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 0;
  min-width: 0;
}

.identity__fact {
  min-width: 0;
  padding: 0 16px;
  border-left: 1px solid var(--line);

  dt {
    color: var(--ink-3);
    font-size: 10px;
    font-weight: 500;
    letter-spacing: 0.06em;
    text-transform: uppercase;
  }

  dd {
    overflow: hidden;
    margin-top: 3px;
    color: var(--ink);
    font-size: 11.5px;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
}

.tabs {
  margin: 20px 0 16px;
}

.unmanagedNotice {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 4px 8px;
  margin-bottom: 14px;
  padding: 10px 14px;
  border: 1px solid var(--line-strong);
  border-left-width: 3px;
  border-radius: var(--radius);
  background: var(--surface);
  color: var(--ink-2);
  font-size: 12.5px;

  strong {
    color: var(--ink);
  }
}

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

.applyBanner__text {
  color: var(--ink);
  font-size: 12.5px;
}

.overviewDescription {
  margin-bottom: 14px;
  color: var(--ink-2);
  font-size: 12.5px;
}

.overviewDescription--muted {
  color: var(--ink-3);
  font-size: 12.5px;
}

.sectionHead {
  margin: 18px 0 8px;
  color: var(--ink-3);
  font-size: 10.5px;
  font-weight: 500;
  letter-spacing: 0.06em;
  text-transform: uppercase;
}

.sectionHead:first-child {
  margin-top: 0;
}

.defs {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  column-gap: 32px;
}

.defs--single {
  grid-template-columns: 1fr;
}

.defs__row {
  display: flex;
  justify-content: space-between;
  gap: 16px;
  padding: 8px 0;
  border-bottom: 1px solid var(--line);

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

.endpointsList {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.endpointBlock {
  padding: 12px 14px;
  border: 1px solid var(--line);
  border-radius: var(--radius-lg);
  background: var(--surface-2);
}

.endpointBlock__head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px 12px;
  margin-bottom: 8px;
}

.endpointBlock__identity {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.endpointBlock__title {
  overflow: hidden;
  color: var(--ink);
  font-size: 13px;
  font-weight: 600;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.endpointBlock__kind {
  color: var(--ink-3);
  font-size: 10.5px;
  letter-spacing: 0.04em;
  text-transform: uppercase;
}

.roleChips {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}

.chip {
  display: inline-block;
  padding: 1px 6px;
  border: 1px solid var(--line-strong);
  border-radius: 2px;
  color: var(--ink-2);
  font-size: 10.5px;
  letter-spacing: 0.04em;
  text-transform: uppercase;
}

.routeHint {
  margin-top: 10px;
  color: var(--ink-3);
  font-size: 12px;
}

.inlineActions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  margin-top: 14px;
}

.notice {
  padding-left: 10px;
  border-left: 2px solid var(--line-strong);
  color: var(--ink-2);
  font-size: 12px;
}

.envTable {
  width: 100%;

  th {
    padding: 8px 16px;
    border-bottom: 1px solid var(--line);
    color: var(--ink-3);
    font-size: 10.5px;
    font-weight: 500;
    letter-spacing: 0.06em;
    text-align: left;
    text-transform: uppercase;
  }

  td {
    padding: 9px 16px;
    border-bottom: 1px solid var(--line);
    font-size: 12px;
  }

  tbody tr:last-child td {
    border-bottom: 0;
  }
}

.envEmpty {
  padding: 16px;
  color: var(--ink-3);
  font-size: 12px;
}

.envEditor {
  padding: 14px 16px 16px;
  border-top: 1px solid var(--line);
}

.envEditor__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.envEditor__head .sectionHead {
  margin: 0;
}

.field__hint {
  margin-top: 5px;
  color: var(--ink-3);
  font-size: 11px;
}

.field__label {
  display: block;
  margin-bottom: 4px;
  color: var(--ink-2);
  font-size: 11.5px;
  font-weight: 500;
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
}

.field__input[aria-invalid="true"] {
  border-color: var(--err);
}

.field__error {
  margin-top: 3px;
  color: var(--err);
  font-size: 11.5px;
}

.field {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.envEditor__error {
  margin-top: 10px;
}

.envRows {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin-top: 12px;
}

.envRow {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1.4fr) auto auto;
  align-items: end;
  gap: 10px;
  padding: 10px;
  border: 1px solid var(--line);
  border-radius: var(--radius);
  background: var(--surface-2);
}

.envRow__secret {
  height: 31px;
  white-space: nowrap;
}

.envEditor__actions {
  display: flex;
  justify-content: flex-end;
  margin-top: 12px;
}

.check {
  display: flex;
  align-items: center;
  gap: 7px;
  color: var(--ink);
  font-size: 12.5px;

  input {
    accent-color: var(--accent);
  }
}

.deployHelp {
  margin-bottom: 14px;
}

.deployHead {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.deployHead__actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.deployDefs {
  margin-top: 14px;
}

.deployBlock {
  margin-top: 14px;
}

.deployMuted {
  margin-top: 8px;
  color: var(--ink-3);
  font-size: 12px;
}

.logsHead {
  margin-top: 18px;
  color: var(--ink-3);
  font-size: 10.5px;
  font-weight: 500;
  letter-spacing: 0.06em;
  text-transform: uppercase;
}

.logsHead--row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.logsSection {
  margin-top: 4px;
}

.logs {
  max-height: 260px;
  margin: 8px 0 0;
  padding: 14px;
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

.containerWrap {
  overflow-x: auto;
  overflow-x: overlay;
  overflow-y: hidden;
  overscroll-behavior-x: contain;
}

.containerTable {
  width: 100%;
  margin-top: 8px;

  th {
    padding: 6px 10px;
    border-bottom: 1px solid var(--line);
    color: var(--ink-3);
    font-size: 10.5px;
    font-weight: 500;
    letter-spacing: 0.06em;
    text-align: left;
    text-transform: uppercase;
  }

  td {
    padding: 8px 10px;
    border-bottom: 1px solid var(--line);
    font-size: 12px;
  }
}

.dangerTitle {
  font-size: 13px;
  font-weight: 600;
}

.dangerBody {
  max-width: 70ch;
  margin: 6px 0 14px;
  color: var(--ink-2);
  font-size: 12.5px;
}

.deleteConfirm {
  color: var(--ink-2);
  font-size: 13px;
}

.deleteError {
  margin-top: 12px;
}

.backLink {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--accent);
  font-size: 12.5px;
  font-weight: 500;
}

.backLink:hover {
  color: var(--accent-hover);
  text-decoration: underline;
}

.detailBackRow {
  margin-bottom: 8px;
}

@media (max-width: 900px) {
  .identity__facts {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    row-gap: 12px;
  }

  .identity__fact:nth-child(odd) {
    border-left: 0;
    padding-left: 0;
  }

  .defs {
    grid-template-columns: 1fr;
  }

  .envRow {
    grid-template-columns: 1fr;
    align-items: stretch;
  }
}
</style>
