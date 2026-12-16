# Keycloak federation and panel administration

Vindegis uses **one Keycloak realm** for the gateway system. The webapp is the
administration UI for that realm: it creates users, assigns `svc-*` service
roles, manages groups and group memberships, and can trigger a user-federation
sync. External identities are linked or synchronised into the same realm; there
is no realm per service.

## What lives where

| Thing | Owner |
|---|---|
| Users, passwords, federated identities | Keycloak |
| `svc-*` service roles | Keycloak; created by the panel or bootstrap |
| Group role mappings and memberships | Keycloak; managed from the panel |
| Panel roles (`vindegis-admin`, `vindegis-operator`, `vindegis-viewer`) | Keycloak; not assignable from the service-role API |
| Service list and route definitions | Panel database and routes file |

The panel uses a confidential Keycloak service client with `manage-users`,
`view-users`, `query-users`, `view-realm`, `manage-realm` and, when an external
Identity Provider is managed outside the panel, the operator's Keycloak console
access.

## Choose the federation model

### OIDC or SAML brokering (recommended for an external IdP)

Use this when the external system can speak OIDC or SAML. Keycloak redirects the
user to the external IdP, then links the federated identity to a local Keycloak
user on first login. No password is duplicated.

1. In Keycloak, open **Identity providers** and add the OIDC or SAML provider.
2. Configure the client ID/secret or signing certificate and the redirect URI
   `https://<keycloak>/realms/<realm>/broker/<alias>/endpoint`.
3. Add a **Group Membership** or **Advanced Group Mapper** (OIDC) or an
   **Advanced Attribute to Group** mapper (SAML) that maps the external groups
   or claims to the Vindegis service groups (`svc-<slug>`).
4. Optionally add a **Role Mapper** if the external IdP already carries
   `svc-*` role names; otherwise let the group mapping grant them.
5. Test with a user that exists only in the external IdP. The panel shows the
   linked Keycloak user; roles come from group membership.

Keycloak links the identity instead of creating a second password. Do not create
a local user with the same username before the first federated login; decide on
a username/email matching policy first.

### Keycloak realm to Keycloak realm (recommended for another realm)

Use OIDC brokering when the users already live in another Keycloak realm, on the
same Keycloak instance or a different one. The source realm authenticates the
user; the Vindegis realm creates or updates its local copy on first login
(`syncMode=IMPORT`).

**Credentials are not copied between realms.** Keycloak stores password hashes
per realm and does not export them. With brokering, the password, MFA and account
state always come from the source realm, so a password change or disablement
there applies on the next login. The Vindegis realm stores the user profile and
the federated identity link, not a second password. If the source realm is
unavailable, its users cannot log in. If you need local password validation in
both realms, use a shared LDAP/AD user-federation source; do not try to copy
hashes.

For the same Keycloak instance, the helper creates the source confidential
client and the target identity provider idempotently:

```bash
KEYCLOAK_ADMIN_PASSWORD=admin \
python deploy/standalone/keycloak/federate_realm.py \
  --server https://sso.example.com/auth \
  --public-server https://sso.example.com/auth \
  --realm vindegis \
  --source-realm employees
```

For an external Keycloak, create the source client first and pass its secret in
`KEYCLOAK_SOURCE_CLIENT_SECRET`:

```bash
KEYCLOAK_ADMIN_PASSWORD=... \
KEYCLOAK_SOURCE_CLIENT_SECRET=... \
python deploy/standalone/keycloak/federate_realm.py \
  --server https://sso.example.com/auth \
  --public-server https://sso.example.com/auth \
  --realm vindegis \
  --source-realm employees \
  --source-server https://other-sso.example.com \
  --source-public-server https://other-sso.example.com \
  --skip-source-client
```

The source client redirect URI is
`<public-server>/realms/<target-realm>/broker/<alias>/endpoint`. The helper uses
`--alias source-realm` by default and `--sync-mode IMPORT`; use `--dry-run` to
see the planned changes. It does not modify the target browser flow: users can
click the source-realm button on the login page, or an operator can add an
Identity Provider Redirector to the browser flow for automatic redirect.

After the first login the user appears in **Access → Users** in the panel. Add
the user to a Vindegis group with the required `svc-*` roles, or map source
groups automatically:

1. In the source realm, add a client-scope mapper that puts the user's groups in
   a token claim such as `groups`.
2. In the Vindegis realm, add an **Advanced Group Mapper** to the identity
   provider for that claim and map the values to Vindegis groups created in the
   panel. The group's `svc-*` role mappings then flow into the target token.
3. Optionally use `--trust-email` when the source realm is trusted to verify
   email addresses; otherwise the first broker login may ask for verification.

The helper can be rerun safely; it updates the existing source client redirect
URI and the target identity provider. It never prints the client secret.

For the same setup performed entirely in the Keycloak Admin Console, with
screenshots and the `Missing parameter: code_challenge_method` PKCE fix, see
[`KEYCLOAK_BROKERING_UI.md`](KEYCLOAK_BROKERING_UI.md).

### LDAP or Active Directory user federation

Use this when a directory is the source of truth for people. Keycloak imports
users and groups on demand and can run a full sync.

1. In Keycloak, open **User federation** and add **LDAP**.
2. Set the connection URL, bind DN/password, users DN and groups DN.
3. Map the directory groups to Vindegis service groups, or let an administrator
   add users to service groups in the panel.
4. Use the panel's **Sync users** button (or
   `POST /api/users/sync`) to trigger `triggerFullSync` on every configured
   User Storage Provider.
5. Confirm a directory user can log in and that group membership yields the
   expected `svc-*` roles.

### SCIM or a custom sync

Keycloak has no built-in SCIM server. If the upstream system cannot speak
OIDC/SAML/LDAP, run a separate SCIM bridge or a panel-side sync job against the
Keycloak Admin API. Preserve a stable identifier (username or email) and use
federated links where possible; do not create duplicate users.

## Panel workflow

1. Create the service, which defines the `svc-<slug>-read`, `svc-<slug>-write`
   and `svc-<slug>-tunnel` role names.
2. Create a group such as `svc-<slug>` in **Access → Keycloak groups** and map
   the service roles to it.
3. Add users to the group, or map the external IdP/LDAP group to it.
4. Optionally assign a role directly to a user in the Users tab. Direct roles
   and group roles are both effective; direct assignments are preserved when a
   group changes.
5. Use **Sync users** only when a User Storage Provider is configured. Brokered
   OIDC/SAML users do not need a manual sync.

## Role semantics

- `roles` and `write_roles` require **any** of the listed roles.
- A group mapping grants its roles to every member; removing the group removes
  the inherited access.
- The panel never writes panel roles through the group API. Panel roles remain
  direct, global assignments.
- The last enabled panel administrator cannot be disabled or deleted; the API
  returns `409 last_admin`.

## Verification

1. Create a user in the panel with a temporary password or send an invite.
2. Add the user to a service group and confirm the group shows the role.
3. Obtain a token and call the service route; the gateway must return 200.
4. Remove the user from the group and confirm the next token loses the role.
5. For LDAP, change a directory group and run **Sync users**; the membership
   must update without creating a duplicate user.
