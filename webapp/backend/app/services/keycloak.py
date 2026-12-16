import logging
import threading
from typing import Any

from keycloak import KeycloakAdmin
from keycloak.exceptions import (
    KeycloakError as SDKKeycloakError,
    KeycloakPutError,
    raise_error_from_response,
)

from app.config import Settings, get_settings

log = logging.getLogger("webapp.keycloak")

SERVICE_ROLE_PREFIX = "svc-"
DEFAULT_REALM_ROLE_DESCRIPTION = "Vindegis service access"

_client_lock = threading.RLock()
_client: KeycloakAdmin | None = None
_client_signature: tuple[Any, ...] | None = None
_service: "KeycloakService | None" = None


class KeycloakError(Exception):
    def __init__(self, status_code: int, code: str, message: str | None = None):
        super().__init__(message or code)
        self.status_code = status_code
        self.code = code
        self.message = message or code


def _response_code(exc: Exception) -> int | None:
    code = getattr(exc, "response_code", None)
    if code is None:
        response = getattr(exc, "response", None)
        code = getattr(response, "status_code", None)
    try:
        return int(code) if code is not None else None
    except (TypeError, ValueError):
        return None


def _upstream_error(exc: Exception) -> KeycloakError:
    code = _response_code(exc)
    if code == 404:
        return KeycloakError(404, "user_not_found", "Keycloak user not found")
    if code == 409:
        return KeycloakError(409, "keycloak_conflict", "Keycloak entity already exists")
    if code == 400:
        return KeycloakError(
            422, "keycloak_invalid_request", "Keycloak rejected the request"
        )
    if code == 403:
        return KeycloakError(
            403, "keycloak_forbidden", "Keycloak Admin API denied the request"
        )
    if isinstance(exc, SDKKeycloakError):
        log.warning(
            "Keycloak Admin API request failed: %s (%s)",
            type(exc).__name__,
            getattr(exc, "response_code", None),
        )
    else:
        # A non-Keycloak exception usually means a client/response-shape or
        # configuration problem. Keep the traceback: it is the only way to
        # diagnose the TypeError-style failures this wrapper sees.
        log.warning(
            "Keycloak Admin API request failed: %s: %s",
            type(exc).__name__,
            exc,
            exc_info=True,
        )
    return KeycloakError(
        502,
        "keycloak_unavailable",
        f"Keycloak Admin API request failed ({type(exc).__name__})",
    )


def _settings_signature(settings: Settings) -> tuple[Any, ...]:
    return (
        settings.keycloak_url,
        settings.keycloak_realm,
        settings.keycloak_admin_client_id,
        settings.keycloak_admin_client_secret,
        settings.keycloak_admin_verify_tls,
        settings.keycloak_timeout_seconds,
    )


def _build_client(settings: Settings) -> KeycloakAdmin:
    # python-keycloak resolves admin paths with
    # urljoin(base_url, "admin/realms/..."). A missing trailing slash makes
    # urljoin treat the last path segment as a file and drop it, so a Keycloak
    # mounted at https://host/auth would call https://host/admin/... instead of
    # https://host/auth/admin/....
    return KeycloakAdmin(
        server_url=settings.keycloak_url.rstrip("/") + "/",
        realm_name=settings.keycloak_realm,
        client_id=settings.keycloak_admin_client_id,
        client_secret_key=settings.keycloak_admin_client_secret,
        verify=settings.keycloak_admin_verify_tls,
        timeout=settings.keycloak_timeout_seconds,
    )


def get_keycloak_client() -> KeycloakAdmin:
    """Return the process-wide Admin API client, creating it on first use."""
    global _client, _client_signature

    settings = get_settings()
    if not settings.keycloak_admin_configured:
        raise KeycloakError(
            503,
            "keycloak_not_configured",
            "Keycloak Admin API is not configured",
        )

    signature = _settings_signature(settings)
    with _client_lock:
        if _client is None or _client_signature != signature:
            _client = _build_client(settings)
            _client_signature = signature
        return _client


def reset_keycloak_admin() -> None:
    """Drop the cached Admin API client and service (used by tests and reloads)."""
    global _client, _client_signature, _service
    with _client_lock:
        _client = None
        _client_signature = None
        _service = None


def get_keycloak_admin() -> "KeycloakService":
    global _service
    with _client_lock:
        if _service is None:
            _service = KeycloakService()
        return _service


def _role_name(role: Any) -> str | None:
    if isinstance(role, dict):
        name = role.get("name")
        return name if isinstance(name, str) and name else None
    if isinstance(role, str) and role:
        return role
    return None


class KeycloakService:
    """Thin, sync wrapper around the Keycloak Admin API for users and roles."""

    def __init__(self, client: Any | None = None):
        self._client = client

    def _admin(self) -> Any:
        if self._client is not None:
            return self._client
        return get_keycloak_client()

    def _execute(self, operation):
        try:
            return operation()
        except KeycloakError:
            raise
        except SDKKeycloakError as exc:
            raise _upstream_error(exc) from exc
        except Exception as exc:
            raise _upstream_error(exc) from exc

    def _panel_role_names(self) -> set[str]:
        return set(get_settings().panel_roles)

    def _admin_role_name(self) -> str:
        return get_settings().admin_role

    @staticmethod
    def _clean_service_roles(
        service_roles: list[str],
        allowed_roles: set[str] | None = None,
    ) -> list[str]:
        desired = sorted({role for role in service_roles if role})
        invalid = [
            role
            for role in service_roles
            if not isinstance(role, str) or not role.startswith(SERVICE_ROLE_PREFIX)
        ]
        if invalid:
            raise KeycloakError(
                422,
                "invalid_service_role",
                "only svc-* service roles can be assigned",
            )
        if allowed_roles is not None:
            disallowed = [role for role in desired if role not in allowed_roles]
            if disallowed:
                raise KeycloakError(
                    422,
                    "invalid_service_role",
                    "role is not available for assignment",
                )
        return desired

    def _ensure_realm_roles(self, client: Any, names: list[str]) -> dict[str, dict]:
        existing = self._realm_roles_by_name(client)
        for role in names:
            if role not in existing:
                client.create_realm_role(
                    {
                        "name": role,
                        "description": DEFAULT_REALM_ROLE_DESCRIPTION,
                        "composite": False,
                        "clientRole": False,
                    },
                    skip_exists=True,
                )
        return self._realm_roles_by_name(client)

    @staticmethod
    def _user_out(user: dict) -> dict:
        return {
            "id": str(user.get("id") or ""),
            "username": user.get("username") or "",
            "email": user.get("email"),
            "first_name": user.get("firstName"),
            "last_name": user.get("lastName"),
            "enabled": bool(user.get("enabled", False)),
        }

    def list_users(self, search: str | None = None) -> list[dict]:
        client = self._admin()
        needle = (search or "").strip()
        query = {"search": needle} if needle else None

        def run():
            users = client.get_users(query) if query is not None else client.get_users()
            return [self._user_out(user) for user in users or []]

        return self._execute(run)

    def get_user_roles(self, user_id: str) -> dict:
        client = self._admin()

        def run():
            client.get_user(user_id)
            roles = client.get_realm_roles_of_user(user_id) or []
            names = {name for name in (_role_name(role) for role in roles) if name}
            panel = self._panel_role_names()
            return {
                "user_id": user_id,
                "service_roles": sorted(
                    name for name in names if name.startswith(SERVICE_ROLE_PREFIX)
                ),
                "panel_roles": sorted(name for name in names if name in panel),
            }

        return self._execute(run)

    def _has_admin_role(self, client: Any, user_id: str) -> bool:
        roles = client.get_realm_roles_of_user(user_id) or []
        admin_role = self._admin_role_name()
        return any(_role_name(role) == admin_role for role in roles)

    def _enabled_admin_count(self, client: Any) -> int | None:
        try:
            members = client.get_realm_role_members(self._admin_role_name()) or []
        except Exception:
            log.warning("could not count panel administrators")
            return None
        return sum(1 for member in members if member.get("enabled", True))

    def _guard_last_admin(self, client: Any, user_id: str, current: dict) -> None:
        if not current.get("enabled", False):
            return
        if not self._has_admin_role(client, user_id):
            return
        count = self._enabled_admin_count(client)
        if count is not None and count <= 1:
            raise KeycloakError(
                409,
                "last_admin",
                "cannot disable or delete the last enabled panel administrator",
            )

    def create_user(
        self,
        *,
        username: str,
        email: str | None = None,
        first_name: str | None = None,
        last_name: str | None = None,
        enabled: bool = True,
        temporary_password: str | None = None,
    ) -> dict:
        client = self._admin()

        def run():
            payload: dict[str, Any] = {
                "username": username,
                "enabled": bool(enabled),
            }
            if email:
                payload["email"] = email
            if first_name:
                payload["firstName"] = first_name
            if last_name:
                payload["lastName"] = last_name
            if temporary_password is None:
                payload["requiredActions"] = ["UPDATE_PASSWORD"]
            user_id = client.create_user(payload)
            if temporary_password:
                client.set_user_password(user_id, temporary_password, temporary=True)
            return self._user_out(client.get_user(user_id))

        return self._execute(run)

    def update_user(self, user_id: str, fields: dict) -> dict:
        client = self._admin()

        def run():
            current = client.get_user(user_id)
            if fields.get("enabled") is False:
                self._guard_last_admin(client, user_id, current)
            payload = {}
            for key, api_key in (
                ("email", "email"),
                ("first_name", "firstName"),
                ("last_name", "lastName"),
                ("enabled", "enabled"),
            ):
                if key in fields:
                    payload[api_key] = fields[key]
            if payload:
                client.update_user(user_id, payload)
            return self._user_out(client.get_user(user_id))

        return self._execute(run)

    def delete_user(self, user_id: str) -> dict:
        client = self._admin()

        def run():
            current = client.get_user(user_id)
            self._guard_last_admin(client, user_id, current)
            client.delete_user(user_id)
            return {"id": user_id}

        return self._execute(run)

    def send_actions_email(
        self, user_id: str, actions: list[str] | None = None
    ) -> dict:
        client = self._admin()
        realm = get_settings().keycloak_realm

        def run():
            client.get_user(user_id)
            response = client.connection.raw_put(
                f"admin/realms/{realm}/users/{user_id}/execute-actions-email",
                data=list(actions or ["UPDATE_PASSWORD"]),
            )
            if not hasattr(response, "status_code"):
                return response if isinstance(response, dict) else {}
            return raise_error_from_response(response, KeycloakPutError) or {}

        return self._execute(run)

    def sync_users(self) -> list[dict]:
        client = self._admin()

        def run():
            components = client.get_components(
                {"type": "org.keycloak.storage.UserStorageProvider"}
            ) or []
            results = []
            for component in components:
                component_id = str(component.get("id") or "")
                if not component_id:
                    continue
                item = {
                    "id": component_id,
                    "name": component.get("name") or "",
                    "provider": component.get("providerId") or "",
                    "ok": True,
                }
                try:
                    client.sync_users(component_id, "triggerFullSync")
                except Exception:
                    item["ok"] = False
                    item["error"] = "sync_failed"
                results.append(item)
            return results

        return self._execute(run)

    @staticmethod
    def _group_out(
        group: dict,
        member_count: int = 0,
        service_roles: list[str] | None = None,
    ) -> dict:
        roles = service_roles or []
        return {
            "id": str(group.get("id") or ""),
            "name": group.get("name") or "",
            "path": group.get("path"),
            "member_count": member_count,
            "service_roles": sorted(
                role for role in roles if role.startswith(SERVICE_ROLE_PREFIX)
            ),
        }

    @staticmethod
    def _group_role_names(roles: list) -> list[str]:
        return sorted(
            name for name in (_role_name(role) for role in roles or []) if name
        )

    def _execute_group(self, operation):
        try:
            return self._execute(operation)
        except KeycloakError as exc:
            if exc.status_code == 404:
                raise KeycloakError(
                    404, "group_not_found", "Keycloak group not found"
                ) from exc
            raise

    def list_groups(self, search: str | None = None) -> list[dict]:
        client = self._admin()
        needle = (search or "").strip()
        query = {"search": needle} if needle else None

        def run():
            groups = client.get_groups(query) or []
            out = []
            for group in groups:
                group_id = str(group.get("id") or "")
                if not group_id:
                    continue
                roles = self._group_role_names(
                    client.get_group_realm_roles(group_id)
                )
                members = client.get_group_members(group_id) or []
                out.append(self._group_out(group, len(members), roles))
            return out

        return self._execute_group(run)

    def get_group(self, group_id: str) -> dict:
        client = self._admin()

        def run():
            group = client.get_group(group_id)
            roles = self._group_role_names(client.get_group_realm_roles(group_id))
            members = client.get_group_members(group_id) or []
            out = self._group_out(group, len(members), roles)
            out["members"] = [self._user_out(member) for member in members]
            return out

        return self._execute_group(run)

    def create_group(
        self,
        name: str,
        service_roles: list[str] | None = None,
        *,
        allowed_roles: set[str] | None = None,
    ) -> dict:
        desired = self._clean_service_roles(service_roles or [], allowed_roles)
        client = self._admin()

        def run():
            group_id = client.create_group({"name": name})
            if not group_id:
                raise KeycloakError(
                    502, "keycloak_unavailable", "Keycloak did not create the group"
                )
            if desired:
                existing = self._ensure_realm_roles(client, desired)
                missing = [role for role in desired if role not in existing]
                if missing:
                    raise KeycloakError(
                        502,
                        "keycloak_unavailable",
                        "Keycloak did not expose the created service roles",
                    )
                client.assign_group_realm_roles(
                    group_id, [existing[role] for role in desired]
                )
            return self.get_group(group_id)

        return self._execute_group(run)

    def delete_group(self, group_id: str) -> dict:
        client = self._admin()

        def run():
            client.get_group(group_id)
            client.delete_group(group_id)
            return {"id": group_id}

        return self._execute_group(run)

    def set_group_roles(
        self,
        group_id: str,
        service_roles: list[str],
        *,
        allowed_roles: set[str] | None = None,
    ) -> dict:
        desired = self._clean_service_roles(service_roles, allowed_roles)
        client = self._admin()

        def run():
            client.get_group(group_id)
            existing = self._ensure_realm_roles(client, desired)
            current_roles = client.get_group_realm_roles(group_id) or []
            current_by_name = {
                name: role
                for role in current_roles
                if (name := _role_name(role)) is not None
            }
            current_service = {
                name
                for name in current_by_name
                if name.startswith(SERVICE_ROLE_PREFIX)
            }
            desired_set = set(desired)
            to_remove = sorted(current_service - desired_set)
            to_add = sorted(desired_set - current_service)
            if to_remove:
                client.delete_group_realm_roles(
                    group_id, [current_by_name[name] for name in to_remove]
                )
            missing = [role for role in to_add if role not in existing]
            if missing:
                raise KeycloakError(
                    502,
                    "keycloak_unavailable",
                    "Keycloak did not expose the created service roles",
                )
            if to_add:
                client.assign_group_realm_roles(
                    group_id, [existing[name] for name in to_add]
                )
            return self.get_group(group_id)

        return self._execute_group(run)

    def add_group_member(self, group_id: str, user_id: str) -> dict:
        client = self._admin()

        def run():
            try:
                client.get_group(group_id)
            except SDKKeycloakError as exc:
                if _response_code(exc) == 404:
                    raise KeycloakError(
                        404, "group_not_found", "Keycloak group not found"
                    ) from exc
                raise
            client.get_user(user_id)
            client.group_user_add(user_id, group_id)
            return self.get_group(group_id)

        return self._execute(run)

    def remove_group_member(self, group_id: str, user_id: str) -> dict:
        client = self._admin()

        def run():
            client.get_group(group_id)
            client.group_user_remove(user_id, group_id)
            return self.get_group(group_id)

        return self._execute_group(run)

    def _realm_roles_by_name(self, client: Any) -> dict[str, dict]:
        roles = client.get_realm_roles() or []
        return {
            name: role
            for role in roles
            if (name := _role_name(role)) is not None
        }

    def set_service_roles(
        self,
        user_id: str,
        service_roles: list[str],
        *,
        allowed_roles: set[str] | None = None,
    ) -> dict:
        """Replace a user's ``svc-*`` roles while preserving every panel role.

        Panel roles are global by design: they gate the console across all
        services and are never written here. ``allowed_roles`` bounds the
        assignment to the roles currently exposed by the panel and is checked
        before any Keycloak call, so a rejected request has no side effects.
        """
        desired = self._clean_service_roles(service_roles, allowed_roles)

        # Resolve the client under the lock, but never hold it across network
        # calls: a slow Keycloak request must not block unrelated requests.
        client = self._admin()

        def run():
            client.get_user(user_id)

            # Re-read after creation so every desired role has an id for
            # assignment, including roles created by a concurrent request.
            existing = self._ensure_realm_roles(client, desired)

            current_roles = client.get_realm_roles_of_user(user_id) or []
            current_by_name = {
                name: role
                for role in current_roles
                if (name := _role_name(role)) is not None
            }
            current_names = set(current_by_name)
            panel = self._panel_role_names()
            current_service = {
                name for name in current_names if name.startswith(SERVICE_ROLE_PREFIX)
            }
            desired_set = set(desired)

            to_remove = sorted(current_service - desired_set)
            to_add = sorted(desired_set - current_service)

            if to_remove:
                client.delete_realm_roles_of_user(
                    user_id,
                    [current_by_name[name] for name in to_remove],
                )
            missing = [name for name in to_add if name not in existing]
            if missing:
                raise KeycloakError(
                    502,
                    "keycloak_unavailable",
                    "Keycloak did not expose the created service roles",
                )
            if to_add:
                client.assign_realm_roles(
                    user_id,
                    [existing[name] for name in to_add],
                )

            return {
                "user_id": user_id,
                "service_roles": desired,
                "panel_roles": sorted(name for name in current_names if name in panel),
                "added": to_add,
                "removed": to_remove,
            }

        return self._execute(run)

    def revoke_service_roles(self, roles: set[str]) -> list[str]:
        """Remove service roles from every user while preserving panel roles."""
        targets = {
            role
            for role in roles
            if isinstance(role, str) and role.startswith(SERVICE_ROLE_PREFIX)
        }
        if not targets:
            return []
        client = self._admin()

        def user_ids():
            users = client.get_users({"max": 10000, "briefRepresentation": True}) or []
            return [str(user["id"]) for user in users if user.get("id")]

        removed: set[str] = set()
        for user_id in self._execute(user_ids):
            current = self.get_user_roles(user_id)["service_roles"]
            remaining = [role for role in current if role not in targets]
            if len(remaining) == len(current):
                continue
            self.set_service_roles(user_id, remaining)
            removed.update(set(current) & targets)
        return sorted(removed)
