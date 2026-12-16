<template>
  <PageHeader
    :eyebrow="t('access.eyebrow')"
    :title="t('access.title')"
    :description="t('access.description')"
  />

  <Panel :title="t('access.usersTitle')">
    <template #actions>
      <AppButton size="sm" :disabled="loading || syncing" @click="syncAllUsers">
        {{ syncing ? t("access.syncing") : t("access.syncUsers") }}
      </AppButton>
      <AppButton size="sm" variant="primary" @click="toggleCreateUser">
        {{ createOpen ? t("access.cancel") : t("access.newUser") }}
      </AppButton>
    </template>

    <form v-if="createOpen" class="createForm" @submit.prevent="submitCreateUser">
      <label class="createForm__field">
        <span>{{ t("access.username") }}</span>
        <input v-model="newUser.username" type="text" maxlength="255" required autocomplete="off" />
      </label>
      <label class="createForm__field">
        <span>{{ t("access.email") }}</span>
        <input v-model="newUser.email" type="email" autocomplete="off" />
      </label>
      <label class="createForm__field">
        <span>{{ t("access.firstName") }}</span>
        <input v-model="newUser.first_name" type="text" autocomplete="off" />
      </label>
      <label class="createForm__field">
        <span>{{ t("access.lastName") }}</span>
        <input v-model="newUser.last_name" type="text" autocomplete="off" />
      </label>
      <label class="createForm__field">
        <span>{{ t("access.temporaryPassword") }}</span>
        <input
          v-model="newUser.temporary_password"
          type="password"
          autocomplete="new-password"
          :placeholder="t('access.temporaryPasswordHint')"
        />
      </label>
      <label class="createForm__check">
        <input v-model="newUser.enabled" type="checkbox" />
        <span>{{ t("access.enabled") }}</span>
      </label>
      <AppButton type="submit" variant="primary" :disabled="creating || !newUser.username.trim()">
        {{ creating ? t("access.creating") : t("access.create") }}
      </AppButton>
    </form>

    <InlineError
      v-if="createError"
      class="usersError"
      :title="t('access.createError')"
      :message="createError"
    />

    <form class="searchBar" role="search" @submit.prevent="runSearch">
      <label class="searchField" for="access-search">
        <span class="searchField__label">{{ t("access.searchLabel") }}</span>
        <input
          id="access-search"
          v-model="search"
          class="searchField__input"
          type="search"
          autocomplete="off"
          :placeholder="t('access.searchPlaceholder')"
          @input="scheduleSearch"
        />
      </label>
      <AppButton type="submit" variant="primary" :disabled="loading">
        {{ loading ? t("access.searching") : t("access.search") }}
      </AppButton>
      <AppButton v-if="search" :disabled="loading" @click="clearSearch">
        {{ t("access.clear") }}
      </AppButton>
    </form>

    <div v-if="keycloakMissing" class="noticeBox" role="status">
      <strong>{{ t("access.keycloakNotConfiguredTitle") }}</strong>
      <p>{{ t("access.keycloakNotConfigured") }}</p>
    </div>

    <InlineError
      v-else-if="error"
      class="usersError"
      :title="t('access.searchError')"
      :message="error"
      :retry-label="t('common.retry')"
      @retry="runSearch"
    />

    <div v-else-if="loading && !users.length" class="usersState">
      <AppSpinner :label="t('access.searching')" />
    </div>

    <EmptyState
      v-else-if="searched && !users.length"
      :title="t('access.empty')"
      :description="t('access.emptyHint')"
    />

    <div v-else-if="users.length" class="usersTable__wrap">
      <table class="usersTable">
        <thead>
          <tr>
            <th scope="col">{{ t("access.columns.user") }}</th>
            <th scope="col">{{ t("access.columns.email") }}</th>
            <th scope="col">{{ t("access.columns.state") }}</th>
            <th scope="col" class="usersTable__actionCol">
              <span class="srOnly">{{ t("access.columns.action") }}</span>
            </th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="user in users"
            :key="user.id"
            class="usersTable__row"
            :class="{ 'is-selected': selected?.id === user.id }"
            tabindex="0"
            @click="selectUser(user)"
            @keydown.enter.prevent="selectUser(user)"
            @keydown.space.prevent="selectUser(user)"
          >
            <td>
              <span class="usersTable__name">{{ userLabel(user) }}</span>
              <span class="usersTable__username mono">{{ user.username || t("common.none") }}</span>
            </td>
            <td class="mono">{{ user.email || t("common.none") }}</td>
            <td>
              <StatusDot
                :tone="user.enabled ? 'ok' : 'muted'"
                :label="t(user.enabled ? 'access.enabled' : 'access.disabled')"
              />
            </td>
            <td class="usersTable__actionCol">
              <span class="selectHint">
                {{ selected?.id === user.id ? t("access.selected") : t("access.select") }}
              </span>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </Panel>

  <Panel v-if="!selected" class="accessEmpty">
    <EmptyState :title="t('access.noSelection')" :description="t('access.noSelectionHint')" />
  </Panel>

  <Panel v-else :title="t('access.selectedUser')">
    <template #actions>
      <AppButton
        v-if="selected.email"
        size="sm"
        :disabled="rolesLoading || saving || userActionLoading"
        @click="sendInvite"
      >
        {{ userActionLoading ? t("access.sending") : t("access.sendInvite") }}
      </AppButton>
      <AppButton
        size="sm"
        :disabled="rolesLoading || saving || userActionLoading"
        @click="toggleUserEnabled"
      >
        {{ selected.enabled ? t("access.disableUser") : t("access.enableUser") }}
      </AppButton>
      <AppButton
        size="sm"
        :disabled="rolesLoading || saving"
        @click="loadRoles(selected.id)"
      >
        {{ rolesLoading ? t("access.loadingRoles") : t("access.reloadRoles") }}
      </AppButton>
    </template>

    <div class="selectedUser">
      <span class="selectedUser__name">{{ userLabel(selected) }}</span>
      <span class="selectedUser__meta mono">{{ selected.email || selected.username || selected.id }}</span>
    </div>

    <div v-if="rolesKeycloakMissing" class="noticeBox" role="status">
      <strong>{{ t("access.keycloakNotConfiguredTitle") }}</strong>
      <p>{{ t("access.keycloakNotConfigured") }}</p>
    </div>

    <InlineError
      v-else-if="rolesError"
      class="rolesError"
      :title="t('access.rolesError')"
      :message="rolesError"
      :retry-label="t('common.retry')"
      @retry="loadRoles(selected.id)"
    />

    <div v-else-if="rolesLoading && !roles" class="usersState">
      <AppSpinner :label="t('access.loadingRoles')" />
    </div>

    <template v-else-if="roles">
      <section class="section">
        <h3 class="section__title">{{ t("access.panelRoles") }}</h3>
        <p class="section__hint">{{ t("access.panelRolesHint") }}</p>
        <div v-if="panelRoles.length" class="chips">
          <span v-for="role in panelRoles" :key="role" class="chip mono">{{ role }}</span>
        </div>
        <p v-else class="section__empty">{{ t("access.noRoles") }}</p>
      </section>

      <section class="section">
        <h3 class="section__title">{{ t("access.serviceRoles") }}</h3>
        <p class="section__hint">{{ t("access.serviceRolesHint") }}</p>

        <EmptyState
          v-if="!availableServices.length"
          :title="t('access.noServices')"
          :description="t('access.noServicesHint')"
        />

        <div v-else class="rolesTable__wrap">
          <table class="rolesTable">
            <thead>
              <tr>
                <th scope="col">{{ t("access.columns.service") }}</th>
                <th scope="col">{{ t("access.read") }}</th>
                <th scope="col">{{ t("access.write") }}</th>
                <th scope="col">{{ t("access.tunnel") }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="service in availableServices" :key="service.service_id">
                <td>
                  <span class="rolesTable__name">{{ service.name }}</span>
                  <span class="rolesTable__slug mono">{{ service.slug }}</span>
                </td>
                <td>
                  <label class="roleCheck">
                    <input
                      type="checkbox"
                      :value="service.read_role"
                      :checked="hasRole(service.read_role)"
                      :disabled="saving"
                      @change="toggleRole(service.read_role, $event.target.checked)"
                    />
                    <span class="mono">{{ service.read_role }}</span>
                  </label>
                </td>
                <td>
                  <label class="roleCheck">
                    <input
                      type="checkbox"
                      :value="service.write_role"
                      :checked="hasRole(service.write_role)"
                      :disabled="saving"
                      @change="toggleRole(service.write_role, $event.target.checked)"
                    />
                    <span class="mono">{{ service.write_role }}</span>
                  </label>
                </td>
                <td>
                  <div v-if="tunnelRoles(service).length" class="tunnelRoles">
                    <label
                      v-for="role in tunnelRoles(service)"
                      :key="role"
                      class="roleCheck"
                    >
                      <input
                        type="checkbox"
                        :value="role"
                        :checked="hasRole(role)"
                        :disabled="saving"
                        @change="toggleRole(role, $event.target.checked)"
                      />
                      <span class="mono">{{ role }}</span>
                    </label>
                  </div>
                  <span v-else class="section__empty">{{ t("common.none") }}</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <div class="saveBar">
        <span class="saveBar__hint">{{ t("access.saveHint") }}</span>
        <AppButton
          variant="primary"
          :disabled="saving || rolesLoading"
          @click="saveRoles"
        >
          {{ saving ? t("access.saving") : t("access.save") }}
        </AppButton>
      </div>
    </template>
  </Panel>

  <div class="groupsPanel">
    <GroupsPanel />
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import { useI18n } from "vue-i18n";

import { normalizeError } from "@/api/http";
import {
  createUser,
  getUserRoles,
  putUserRoles,
  searchUsers,
  sendUserActionsEmail,
  syncUsers as syncUsersRequest,
  updateUser,
} from "@/api/users";
import AppButton from "@/components/AppButton.vue";
import AppSpinner from "@/components/AppSpinner.vue";
import EmptyState from "@/components/EmptyState.vue";
import GroupsPanel from "@/components/GroupsPanel.vue";
import InlineError from "@/components/InlineError.vue";
import PageHeader from "@/components/PageHeader.vue";
import Panel from "@/components/Panel.vue";
import StatusDot from "@/components/StatusDot.vue";
import { useUiStore } from "@/stores/ui";

const { t } = useI18n();
const ui = useUiStore();

const search = ref("");
const users = ref([]);
const loading = ref(false);
const error = ref("");
const keycloakMissing = ref(false);
const searched = ref(false);

const selected = ref(null);
const roles = ref(null);
const rolesLoading = ref(false);
const rolesError = ref("");
const rolesKeycloakMissing = ref(false);
const selectedRoles = ref(new Set());
const saving = ref(false);
const createOpen = ref(false);
const newUser = ref({
  username: "",
  email: "",
  first_name: "",
  last_name: "",
  temporary_password: "",
  enabled: true,
});
const creating = ref(false);
const createError = ref("");
const syncing = ref(false);
const userActionLoading = ref(false);

const panelRoles = computed(() => roles.value?.panel_roles || []);
const availableServices = computed(() => roles.value?.available_services || []);

let debounceTimer = null;
let searchToken = 0;
let rolesToken = 0;

function isKeycloakMissing(normalized) {
  return normalized?.code === "keycloak_not_configured";
}

function userLabel(user) {
  if (!user) return "";
  const name = [user.first_name, user.last_name].filter(Boolean).join(" ").trim();
  return name || user.username || user.email || user.id || "";
}

function scheduleSearch() {
  if (debounceTimer) window.clearTimeout(debounceTimer);
  debounceTimer = window.setTimeout(runSearch, 350);
}

async function runSearch() {
  if (debounceTimer) {
    window.clearTimeout(debounceTimer);
    debounceTimer = null;
  }
  const token = ++searchToken;
  loading.value = true;
  error.value = "";
  keycloakMissing.value = false;
  searched.value = true;

  try {
    const result = await searchUsers(search.value.trim());
    if (token !== searchToken) return;
    users.value = Array.isArray(result) ? result : [];
  } catch (err) {
    if (token !== searchToken) return;
    const normalized = normalizeError(err);
    users.value = [];
    if (isKeycloakMissing(normalized)) {
      keycloakMissing.value = true;
      error.value = "";
    } else {
      error.value = normalized.message;
    }
  } finally {
    if (token === searchToken) loading.value = false;
  }
}

function clearSearch() {
  search.value = "";
  runSearch();
}

async function selectUser(user) {
  if (saving.value) return;
  selected.value = user;
  selectedRoles.value = new Set();
  roles.value = null;
  await loadRoles(user.id);
}

async function loadRoles(userId) {
  if (!userId) return;
  const token = ++rolesToken;
  rolesLoading.value = true;
  rolesError.value = "";
  rolesKeycloakMissing.value = false;

  try {
    const data = await getUserRoles(userId);
    if (token !== rolesToken || selected.value?.id !== userId) return;
    roles.value = data;
    selectedRoles.value = new Set(data.service_roles || []);
  } catch (err) {
    if (token !== rolesToken || selected.value?.id !== userId) return;
    const normalized = normalizeError(err);
    roles.value = null;
    if (isKeycloakMissing(normalized)) {
      rolesKeycloakMissing.value = true;
    } else {
      rolesError.value = normalized.message;
    }
  } finally {
    if (token === rolesToken) rolesLoading.value = false;
  }
}

function hasRole(role) {
  return Boolean(role) && selectedRoles.value.has(role);
}

function toggleRole(role, enabled) {
  if (!role) return;
  const next = new Set(selectedRoles.value);
  if (enabled) next.add(role);
  else next.delete(role);
  selectedRoles.value = next;
}

function tunnelRoles(service) {
  if (Array.isArray(service?.tunnel_roles) && service.tunnel_roles.length) {
    return service.tunnel_roles;
  }
  return service?.tunnel_role ? [service.tunnel_role] : [];
}

function knownServiceRoles() {
  const allowed = new Set();
  for (const service of availableServices.value) {
    if (service.read_role) allowed.add(service.read_role);
    if (service.write_role) allowed.add(service.write_role);
    for (const role of tunnelRoles(service)) allowed.add(role);
  }
  return allowed;
}

async function saveRoles() {
  if (!selected.value || saving.value || !roles.value) return;
  const userId = selected.value.id;
  const name = userLabel(selected.value);
  saving.value = true;
  rolesKeycloakMissing.value = false;

  try {
    const allowed = knownServiceRoles();
    const nextRoles = Array.from(selectedRoles.value)
      .filter((role) => allowed.has(role))
      .sort();
    selectedRoles.value = new Set(nextRoles);
    const result = await putUserRoles(userId, nextRoles);
    if (selected.value?.id !== userId) return;
    ui.notify(t("access.saveSuccess", { name }), "info");
    if (result?.service_roles) {
      roles.value = result;
      selectedRoles.value = new Set(result.service_roles || []);
    }
    await loadRoles(userId);
  } catch (err) {
    const normalized = normalizeError(err);
    if (isKeycloakMissing(normalized)) {
      rolesKeycloakMissing.value = true;
      ui.notify(t("access.keycloakNotConfiguredTitle"), "error", 12000);
    } else {
      ui.notify(t("access.saveError", { message: normalized.message }), "error", 12000);
    }
  } finally {
    saving.value = false;
  }
}

function toggleCreateUser() {
  createOpen.value = !createOpen.value;
  createError.value = "";
}

function resetNewUser() {
  newUser.value = {
    username: "",
    email: "",
    first_name: "",
    last_name: "",
    temporary_password: "",
    enabled: true,
  };
}

async function submitCreateUser() {
  if (creating.value) return;
  const username = newUser.value.username.trim();
  if (!username) return;
  creating.value = true;
  createError.value = "";
  try {
    const user = await createUser({
      username,
      email: newUser.value.email.trim() || null,
      first_name: newUser.value.first_name.trim() || null,
      last_name: newUser.value.last_name.trim() || null,
      temporary_password: newUser.value.temporary_password || null,
      enabled: newUser.value.enabled,
    });
    ui.notify(t("access.userCreated", { name: username }), "info");
    createOpen.value = false;
    resetNewUser();
    await runSearch();
    await selectUser(user);
  } catch (err) {
    createError.value = normalizeError(err).message;
  } finally {
    creating.value = false;
  }
}

async function toggleUserEnabled() {
  if (!selected.value || userActionLoading.value) return;
  userActionLoading.value = true;
  const userId = selected.value.id;
  try {
    const updated = await updateUser(userId, { enabled: !selected.value.enabled });
    if (selected.value?.id === userId) selected.value = { ...selected.value, ...updated };
    const index = users.value.findIndex((user) => user.id === userId);
    if (index >= 0) users.value[index] = { ...users.value[index], ...updated };
    ui.notify(
      t(updated.enabled ? "access.userEnabled" : "access.userDisabled", {
        name: userLabel(updated),
      }),
      "info",
    );
  } catch (err) {
    ui.notify(
      t("access.userUpdateError", { message: normalizeError(err).message }),
      "error",
      12000,
    );
  } finally {
    userActionLoading.value = false;
  }
}

async function sendInvite() {
  if (!selected.value || userActionLoading.value) return;
  userActionLoading.value = true;
  try {
    await sendUserActionsEmail(selected.value.id);
    ui.notify(t("access.inviteSent", { name: userLabel(selected.value) }), "info");
  } catch (err) {
    ui.notify(
      t("access.inviteError", { message: normalizeError(err).message }),
      "error",
      12000,
    );
  } finally {
    userActionLoading.value = false;
  }
}

async function syncAllUsers() {
  if (syncing.value) return;
  syncing.value = true;
  try {
    const result = await syncUsersRequest();
    ui.notify(result?.message || t("access.syncDone"), "info");
    await runSearch();
  } catch (err) {
    ui.notify(
      t("access.syncError", { message: normalizeError(err).message }),
      "error",
      12000,
    );
  } finally {
    syncing.value = false;
  }
}

onMounted(runSearch);

onBeforeUnmount(() => {
  if (debounceTimer) window.clearTimeout(debounceTimer);
});
</script>

<style scoped lang="scss">
.groupsPanel {
  display: block;
  margin-top: 16px;
}

.createForm {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
  align-items: end;
  gap: 10px;
  margin-bottom: 14px;
  padding: 12px;
  border: 1px solid var(--line);
  border-radius: var(--radius);
  background: var(--surface-2);
}

.createForm__field {
  display: flex;
  flex-direction: column;
  gap: 4px;

  span {
    color: var(--ink-2);
    font-size: 11.5px;
    font-weight: 500;
  }

  input {
    width: 100%;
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
}

.createForm__check {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 32px;
  color: var(--ink-2);
  font-size: 12px;
}

.searchBar {
  display: flex;
  align-items: flex-end;
  flex-wrap: wrap;
  gap: 10px;
  margin-bottom: 14px;
}

.searchField {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 4px;
  min-width: 220px;
}

.searchField__label {
  color: var(--ink-2);
  font-size: 11.5px;
  font-weight: 500;
}

.searchField__input {
  width: 100%;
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

.noticeBox {
  margin-bottom: 12px;
  padding: 12px 14px;
  border: 1px solid var(--warn);
  border-left-width: 3px;
  border-radius: var(--radius);
  background: var(--surface);

  strong {
    display: block;
    color: var(--ink);
    font-size: 12.5px;
    font-weight: 600;
  }

  p {
    margin-top: 4px;
    color: var(--ink-2);
    font-size: 12.5px;
  }
}

.usersError,
.rolesError {
  margin-bottom: 12px;
}

.usersState {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 90px;
}

.usersTable__wrap,
.rolesTable__wrap {
  position: relative;
  overflow-x: auto;
  overflow-x: overlay;
  overflow-y: hidden;
  overscroll-behavior-x: contain;
}

.usersTable,
.rolesTable {
  width: 100%;
}

.usersTable th,
.rolesTable th {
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

.usersTable td,
.rolesTable td {
  padding: 9px 12px;
  border-bottom: 1px solid var(--line);
  font-size: 12.5px;
  vertical-align: middle;
}

.usersTable tbody tr:last-child td,
.rolesTable tbody tr:last-child td {
  border-bottom: 0;
}

.usersTable__row {
  cursor: pointer;

  &:hover {
    background: var(--row-hover);
  }

  &.is-selected {
    background: var(--row-hover);
  }
}

.usersTable__name,
.usersTable__username {
  display: block;
}

.usersTable__username {
  margin-top: 1px;
  color: var(--ink-3);
  font-size: 11px;
}

.usersTable__actionCol {
  width: 1%;
  text-align: right;
  white-space: nowrap;
}

.selectHint {
  color: var(--accent);
  font-size: 11.5px;
}

.accessEmpty {
  margin-top: 16px;
}

.selectedUser {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 6px 10px;
  margin-bottom: 14px;
  padding-bottom: 12px;
  border-bottom: 1px solid var(--line);
}

.selectedUser__name {
  color: var(--ink);
  font-size: 13.5px;
  font-weight: 600;
}

.selectedUser__meta {
  color: var(--ink-3);
  font-size: 11.5px;
}

.section {
  padding: 12px 0;

  & + & {
    border-top: 1px solid var(--line);
  }
}

.section__title {
  font-size: 12.5px;
  font-weight: 600;
}

.section__hint {
  margin-top: 3px;
  color: var(--ink-3);
  font-size: 11.5px;
}

.section__empty {
  margin-top: 8px;
  color: var(--ink-2);
  font-size: 12px;
}

.chips {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  margin-top: 8px;
}

.chip {
  display: inline-block;
  padding: 1px 6px;
  border: 1px solid var(--line-strong);
  border-radius: 2px;
  color: var(--ink-2);
  font-size: 10.5px;
}

.rolesTable {
  margin-top: 8px;

  th:first-child,
  td:first-child {
    padding-left: 0;
  }
}

.rolesTable__name {
  display: block;
  color: var(--ink);
  font-size: 12.5px;
  font-weight: 500;
}

.rolesTable__slug {
  display: block;
  margin-top: 1px;
  color: var(--ink-3);
  font-size: 11px;
}

.roleCheck {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  color: var(--ink-2);
  font-size: 11.5px;

  input {
    flex: none;
    accent-color: var(--accent);
  }
}

.tunnelRoles {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.saveBar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 12px;
  margin-top: 4px;
  padding-top: 14px;
  border-top: 1px solid var(--line);
}

.saveBar__hint {
  color: var(--ink-3);
  font-size: 11.5px;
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
  .searchField {
    flex-basis: 100%;
  }
}
</style>
