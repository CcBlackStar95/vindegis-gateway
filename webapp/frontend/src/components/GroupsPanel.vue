<template>
  <Panel :title="t('access.groupsTitle')">
    <template #actions>
      <AppButton size="sm" :disabled="loading || creating" @click="toggleCreate">
        {{ createOpen ? t("access.cancel") : t("access.newGroup") }}
      </AppButton>
    </template>

    <form v-if="createOpen" class="groupForm" @submit.prevent="createGroup">
      <label class="groupForm__field">
        <span>{{ t("access.groupName") }}</span>
        <input
          v-model="newName"
          type="text"
          maxlength="128"
          autocomplete="off"
          :placeholder="t('access.groupNamePlaceholder')"
        />
      </label>
      <AppButton type="submit" variant="primary" :disabled="creating || !newName.trim()">
        {{ creating ? t("access.creating") : t("access.create") }}
      </AppButton>
    </form>

    <InlineError
      v-if="createError"
      class="groupError"
      :title="t('access.groupCreateError')"
      :message="createError"
    />

    <form class="searchBar" role="search" @submit.prevent="loadGroups">
      <label class="searchField">
        <span>{{ t("access.searchGroupsLabel") }}</span>
        <input
          v-model="search"
          type="search"
          autocomplete="off"
          :placeholder="t('access.searchGroupsPlaceholder')"
        />
      </label>
      <AppButton type="submit" :disabled="loading">
        {{ loading ? t("access.searching") : t("access.search") }}
      </AppButton>
    </form>

    <div v-if="keycloakMissing" class="noticeBox" role="status">
      <strong>{{ t("access.keycloakNotConfiguredTitle") }}</strong>
      <p>{{ t("access.keycloakNotConfigured") }}</p>
    </div>

    <InlineError
      v-else-if="error"
      class="groupError"
      :title="t('access.groupSearchError')"
      :message="error"
      :retry-label="t('common.retry')"
      @retry="loadGroups"
    />

    <div v-else-if="loading && !groups.length" class="groupState">
      <AppSpinner :label="t('access.searching')" />
    </div>

    <EmptyState
      v-else-if="!groups.length"
      :title="t('access.noGroups')"
      :description="t('access.noGroupsHint')"
    />

    <div v-else class="groupTable__wrap">
      <table class="groupTable">
        <thead>
          <tr>
            <th scope="col">{{ t("access.columns.group") }}</th>
            <th scope="col">{{ t("access.columns.members") }}</th>
            <th scope="col">{{ t("access.columns.roles") }}</th>
            <th scope="col" class="groupTable__actionCol">
              <span class="srOnly">{{ t("access.columns.action") }}</span>
            </th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="group in groups"
            :key="group.id"
            class="groupTable__row"
            :class="{ 'is-selected': selected?.id === group.id }"
            tabindex="0"
            @click="selectGroup(group)"
            @keydown.enter.prevent="selectGroup(group)"
            @keydown.space.prevent="selectGroup(group)"
          >
            <td>
              <span class="groupTable__name">{{ group.name }}</span>
              <span class="groupTable__path mono">{{ group.path || t("common.none") }}</span>
            </td>
            <td class="mono">{{ group.member_count }}</td>
            <td class="mono">{{ group.service_roles.length }}</td>
            <td class="groupTable__actionCol">
              <span class="selectHint">
                {{ selected?.id === group.id ? t("access.selected") : t("access.select") }}
              </span>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </Panel>

  <Panel v-if="!selected" class="groupEmpty">
    <EmptyState :title="t('access.noGroupSelection')" :description="t('access.noGroupSelectionHint')" />
  </Panel>

  <Panel v-else :title="t('access.selectedGroup')">
    <template #actions>
      <AppButton size="sm" :disabled="detailLoading || saving" @click="loadDetail(selected.id)">
        {{ detailLoading ? t("access.loadingGroup") : t("access.reloadGroup") }}
      </AppButton>
      <AppButton size="sm" variant="danger" :disabled="detailLoading || saving" @click="deleteSelected">
        {{ t("access.deleteGroup") }}
      </AppButton>
    </template>

    <div class="selectedGroup">
      <span class="selectedGroup__name">{{ selected.name }}</span>
      <span class="selectedGroup__path mono">{{ selected.path || selected.id }}</span>
    </div>

    <InlineError
      v-if="detailError"
      class="groupError"
      :title="t('access.groupLoadError')"
      :message="detailError"
      :retry-label="t('common.retry')"
      @retry="loadDetail(selected.id)"
    />

    <div v-else-if="detailLoading && !detail" class="groupState">
      <AppSpinner :label="t('access.loadingGroup')" />
    </div>

    <template v-else-if="detail">
      <section class="section">
        <h3 class="section__title">{{ t("access.serviceRoles") }}</h3>
        <p class="section__hint">{{ t("access.groupRolesHint") }}</p>

        <EmptyState
          v-if="!availableServices.length"
          :title="t('access.noServices')"
          :description="t('access.noServicesHint')"
        />

        <div v-else class="roleTable__wrap">
          <table class="roleTable">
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
                  <span class="roleTable__name">{{ service.name }}</span>
                  <span class="roleTable__slug mono">{{ service.slug }}</span>
                </td>
                <td class="roleCell">
                  <label class="roleCheck">
                    <input
                      type="checkbox"
                      :checked="hasRole(service.read_role)"
                      :disabled="saving"
                      @change="toggleRole(service.read_role, $event.target.checked)"
                    />
                    <span class="mono">{{ service.read_role }}</span>
                  </label>
                </td>
                <td class="roleCell">
                  <label class="roleCheck">
                    <input
                      type="checkbox"
                      :checked="hasRole(service.write_role)"
                      :disabled="saving"
                      @change="toggleRole(service.write_role, $event.target.checked)"
                    />
                    <span class="mono">{{ service.write_role }}</span>
                  </label>
                </td>
                <td class="roleCell">
                  <div v-if="tunnelRoles(service).length" class="tunnelRoles">
                    <label
                      v-for="role in tunnelRoles(service)"
                      :key="role"
                      class="roleCheck"
                    >
                      <input
                        type="checkbox"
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

        <div class="saveBar">
          <span class="saveBar__hint">{{ t("access.groupSaveHint") }}</span>
          <AppButton variant="primary" :disabled="saving || detailLoading" @click="saveRoles">
            {{ saving ? t("access.saving") : t("access.save") }}
          </AppButton>
        </div>
      </section>

      <section class="section">
        <h3 class="section__title">{{ t("access.groupMembers") }}</h3>
        <p class="section__hint">{{ t("access.groupMembersHint") }}</p>

        <div class="memberForm">
          <select v-model="memberToAdd" :disabled="addingMember || !users.length">
            <option value="">{{ t("access.chooseUser") }}</option>
            <option v-for="user in users" :key="user.id" :value="user.id">
              {{ user.username }} ({{ user.email || user.id }})
            </option>
          </select>
          <AppButton :disabled="!memberToAdd || addingMember" @click="addMember">
            {{ addingMember ? t("access.adding") : t("access.addMember") }}
          </AppButton>
        </div>

        <ul v-if="detail.members.length" class="memberList">
          <li v-for="member in detail.members" :key="member.id" class="memberList__item">
            <span>
              <strong>{{ member.username }}</strong>
              <span class="mono">{{ member.email || member.id }}</span>
            </span>
            <AppButton size="sm" :disabled="addingMember" @click="removeMember(member)">
              {{ t("access.remove") }}
            </AppButton>
          </li>
        </ul>
        <p v-else class="section__empty">{{ t("access.noGroupMembers") }}</p>
      </section>
    </template>
  </Panel>
</template>

<script setup>
import { computed, onMounted, ref } from "vue";
import { useI18n } from "vue-i18n";

import {
  addGroupMember,
  createGroup as createGroupRequest,
  deleteGroup as deleteGroupRequest,
  getGroup,
  listGroups,
  putGroupRoles,
  removeGroupMember,
} from "@/api/groups";
import { normalizeError } from "@/api/http";
import { searchUsers } from "@/api/users";
import AppButton from "@/components/AppButton.vue";
import AppSpinner from "@/components/AppSpinner.vue";
import EmptyState from "@/components/EmptyState.vue";
import InlineError from "@/components/InlineError.vue";
import Panel from "@/components/Panel.vue";
import { useUiStore } from "@/stores/ui";

const { t } = useI18n();
const ui = useUiStore();

const groups = ref([]);
const loading = ref(false);
const error = ref("");
const keycloakMissing = ref(false);
const search = ref("");
const selected = ref(null);
const detail = ref(null);
const detailLoading = ref(false);
const detailError = ref("");
const groupRoles = ref(new Set());
const saving = ref(false);
const createOpen = ref(false);
const newName = ref("");
const creating = ref(false);
const createError = ref("");
const users = ref([]);
const memberToAdd = ref("");
const addingMember = ref(false);

const availableServices = computed(() => detail.value?.available_services || []);

function isKeycloakMissing(normalized) {
  return normalized?.code === "keycloak_not_configured";
}

function tunnelRoles(service) {
  if (Array.isArray(service?.tunnel_roles) && service.tunnel_roles.length) {
    return service.tunnel_roles;
  }
  return service?.tunnel_role ? [service.tunnel_role] : [];
}

function hasRole(role) {
  return Boolean(role) && groupRoles.value.has(role);
}

function toggleRole(role, enabled) {
  if (!role) return;
  const next = new Set(groupRoles.value);
  if (enabled) next.add(role);
  else next.delete(role);
  groupRoles.value = next;
}

async function loadGroups() {
  loading.value = true;
  error.value = "";
  keycloakMissing.value = false;
  try {
    groups.value = await listGroups(search.value.trim());
  } catch (err) {
    const normalized = normalizeError(err);
    groups.value = [];
    if (isKeycloakMissing(normalized)) keycloakMissing.value = true;
    else error.value = normalized.message;
  } finally {
    loading.value = false;
  }
}

async function selectGroup(group) {
  selected.value = group;
  detail.value = null;
  groupRoles.value = new Set();
  await loadDetail(group.id);
}

async function loadDetail(groupId) {
  if (!groupId) return;
  detailLoading.value = true;
  detailError.value = "";
  try {
    const data = await getGroup(groupId);
    if (selected.value?.id !== groupId) return;
    detail.value = data;
    groupRoles.value = new Set(data.service_roles || []);
  } catch (err) {
    detail.value = null;
    detailError.value = normalizeError(err).message;
  } finally {
    detailLoading.value = false;
  }
}

function toggleCreate() {
  createOpen.value = !createOpen.value;
  createError.value = "";
}

async function createGroup() {
  const name = newName.value.trim();
  if (!name || creating.value) return;
  creating.value = true;
  createError.value = "";
  try {
    const group = await createGroupRequest({ name, roles: [] });
    ui.notify(t("access.groupCreated", { name }), "info");
    newName.value = "";
    createOpen.value = false;
    await loadGroups();
    selected.value = group;
    await loadDetail(group.id);
  } catch (err) {
    createError.value = normalizeError(err).message;
  } finally {
    creating.value = false;
  }
}

async function saveRoles() {
  if (!selected.value || saving.value) return;
  saving.value = true;
  try {
    const data = await putGroupRoles(selected.value.id, Array.from(groupRoles.value).sort());
    detail.value = data;
    groupRoles.value = new Set(data.service_roles || []);
    ui.notify(t("access.groupRolesSaved"), "info");
    await loadGroups();
  } catch (err) {
    ui.notify(t("access.groupSaveError", { message: normalizeError(err).message }), "error", 12000);
  } finally {
    saving.value = false;
  }
}

async function addMember() {
  if (!selected.value || !memberToAdd.value || addingMember.value) return;
  addingMember.value = true;
  try {
    const data = await addGroupMember(selected.value.id, memberToAdd.value);
    detail.value = data;
    memberToAdd.value = "";
    ui.notify(t("access.memberAdded"), "info");
    await loadGroups();
  } catch (err) {
    ui.notify(t("access.memberAddError", { message: normalizeError(err).message }), "error", 12000);
  } finally {
    addingMember.value = false;
  }
}

async function removeMember(member) {
  if (!selected.value || addingMember.value) return;
  addingMember.value = true;
  try {
    const data = await removeGroupMember(selected.value.id, member.id);
    detail.value = data;
    ui.notify(t("access.memberRemoved"), "info");
    await loadGroups();
  } catch (err) {
    ui.notify(t("access.memberRemoveError", { message: normalizeError(err).message }), "error", 12000);
  } finally {
    addingMember.value = false;
  }
}

async function deleteSelected() {
  if (!selected.value) return;
  if (!window.confirm(t("access.deleteGroupConfirm", { name: selected.value.name }))) return;
  saving.value = true;
  try {
    await deleteGroupRequest(selected.value.id);
    ui.notify(t("access.groupDeleted"), "info");
    selected.value = null;
    detail.value = null;
    await loadGroups();
  } catch (err) {
    ui.notify(t("access.groupDeleteError", { message: normalizeError(err).message }), "error", 12000);
  } finally {
    saving.value = false;
  }
}

async function loadUsers() {
  try {
    users.value = await searchUsers("");
  } catch {
    users.value = [];
  }
}

onMounted(async () => {
  await Promise.all([loadGroups(), loadUsers()]);
});
</script>

<style scoped lang="scss">
.groupForm,
.searchBar,
.memberForm {
  display: flex;
  align-items: flex-end;
  flex-wrap: wrap;
  gap: 10px;
  margin-bottom: 14px;
}

.groupForm__field,
.searchField {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 4px;
  min-width: 220px;

  span {
    color: var(--ink-2);
    font-size: 11.5px;
    font-weight: 500;
  }
}

.groupForm input,
.searchField input,
.memberForm select {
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

.memberForm select {
  flex: 1;
  min-width: 240px;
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

.groupError {
  margin-bottom: 12px;
}

.groupState {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 90px;
}

.groupTable__wrap,
.roleTable__wrap {
  position: relative;
  overflow-x: auto;
  overflow-x: overlay;
  overflow-y: hidden;
  overscroll-behavior-x: contain;
}

.groupTable,
.roleTable {
  width: 100%;
}

.groupTable th,
.roleTable th {
  padding: 8px 12px;
  border-bottom: 1px solid var(--line);
  color: var(--ink-3);
  font-size: 11px;
  font-weight: 600;
  text-align: left;
  text-transform: uppercase;
  letter-spacing: 0.04em;
}

.groupTable td,
.roleTable td {
  padding: 10px 12px;
  border-bottom: 1px solid var(--line);
  color: var(--ink);
  font-size: 12.5px;
  vertical-align: middle;
}

.groupTable__row {
  cursor: pointer;

  &:hover {
    background: var(--surface-2);
  }

  &.is-selected {
    background: var(--accent-soft);
  }
}

.groupTable__name,
.roleTable__name {
  display: block;
  font-weight: 600;
}

.groupTable__path,
.roleTable__slug {
  display: block;
  margin-top: 2px;
  color: var(--ink-3);
  font-size: 11px;
}

.groupTable__actionCol {
  width: 1%;
  white-space: nowrap;
}

.selectHint {
  color: var(--ink-3);
  font-size: 11.5px;
}

.selectedGroup {
  display: flex;
  flex-direction: column;
  gap: 3px;
  margin-bottom: 16px;
}

.selectedGroup__name {
  font-size: 15px;
  font-weight: 600;
}

.selectedGroup__path {
  color: var(--ink-3);
  font-size: 11.5px;
}

.section {
  margin-top: 18px;

  &:first-of-type {
    margin-top: 0;
  }
}

.section__title {
  font-size: 12.5px;
  font-weight: 600;
}

.section__hint,
.saveBar__hint {
  margin-top: 3px;
  color: var(--ink-2);
  font-size: 11.5px;
}

.section__empty {
  margin-top: 8px;
  color: var(--ink-3);
  font-size: 12px;
}

.roleCell {
  white-space: nowrap;
}

.tunnelRoles {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.roleCheck {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 11.5px;
}

.saveBar {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 12px;
  margin-top: 14px;
}

.memberList {
  margin-top: 10px;
  border-top: 1px solid var(--line);
}

.memberList__item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 8px 0;
  border-bottom: 1px solid var(--line);

  span {
    display: flex;
    flex-direction: column;
    gap: 2px;
    font-size: 12.5px;
  }

  .mono {
    color: var(--ink-3);
    font-size: 11px;
  }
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

.groupEmpty {
  margin-top: 16px;
}
</style>
