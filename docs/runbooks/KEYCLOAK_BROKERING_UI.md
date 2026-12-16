# Keycloak UI guide: brokering Other Realm users into Vindegis

This is the UI-only walkthrough for letting users from a source realm
(**Other Realm**) sign in to a target realm (**Vindegis**) through OIDC identity
brokering. The example uses the standard Keycloak OIDC broker flow:

- Keycloak base URL: `https://keycloak.example.com/auth` (the `/auth` prefix is
  part of the issuer and every callback);
- source realm: **Other Realm** (realm ID `other-realm`);
- target realm: `vindegis`;
- broker alias: `other-realm`;
- source broker client: `vindegis-broker` (substitute the name you create).

The screenshots were captured from Keycloak 26.4 in a disposable local
environment. Hostnames, secrets and realm names in your instance will differ;
the menu names and fields are the same. Use **Ctrl+F** on the Keycloak Admin
Console if a label has moved.

This guide is for UI-only instances. For a repeatable CLI setup, use
[`federate_realm.py`](../../deploy/standalone/keycloak/federate_realm.py); the
general federation/role model is in
[`KEYCLOAK_FEDERATION.md`](KEYCLOAK_FEDERATION.md).

> **Credential model.** Keycloak does not export password hashes between realms.
> With brokering, Other Realm always authenticates the user. Vindegis creates a local
> user on first login and links it to the Other Realm identity. Password changes, MFA
> changes and account disablement in Other Realm apply on the next login; there is no
> second password stored in Vindegis. If Other Realm is unavailable, its users cannot
> log in. For local password validation in both realms, use a shared LDAP/AD
> user-federation source instead.

![Other Realm selected in the Keycloak Admin Console](../images/keycloak-brokering/01-other-realm.png)

## 1. Before you start

Confirm these values before changing anything:

| Item | Example | Notes |
|---|---|---|
| Keycloak base URL | `https://keycloak.example.com/auth` | Include `/auth` if Keycloak is mounted there. No trailing slash is required. |
| Source realm | **Other Realm** (`other-realm`) | Users and credentials live here. |
| Target realm | `vindegis` | Applications and the gateway trust tokens from here. |
| Broker alias | `other-realm` | Lowercase; used in the callback path. |
| Source client ID | `vindegis-broker` | Confidential OIDC client in Other Realm. |
| Source discovery | `https://keycloak.example.com/auth/realms/other-realm/.well-known/openid-configuration` | Use the browser-reachable URL. |
| Target callback | `https://keycloak.example.com/auth/realms/vindegis/broker/other-realm/endpoint` | Must match exactly. |

You need Admin Console access to both realms. For two different Keycloak
installations, also confirm network/TLS reachability from the Vindegis Keycloak
to Other Realm's discovery, token and JWKS endpoints.

## 2. Create the OIDC client in Other Realm

1. Select **Other Realm** (`other-realm`) in the realm selector.
2. Open **Clients** and choose **Create client**.
3. Keep **Client type** = `OpenID Connect`.
4. Set **Client ID** = `vindegis-broker` and a recognisable name.
5. On the capability screen:
   - **Client authentication**: ON;
   - **Standard flow**: ON;
   - **Direct access grants**: OFF;
   - **Service accounts roles**: OFF.
6. Set **Valid redirect URIs** to the exact target callback:
   `https://<KEYCLOAK_HOST>/auth/realms/vindegis/broker/other-realm/endpoint`.
   Do not use a wildcard for the broker client.
7. Leave **Web origins** empty and save.

![Other Realm clients list](../images/keycloak-brokering/02-other-realm-clients.png)

![Broker client settings](../images/keycloak-brokering/03-other-realm-client-settings.png)

### Copy the client secret

Open the client's **Credentials** tab and copy the **Client secret**. Paste it
only into the Vindegis identity-provider form; never into documentation, chat
or logs. If your Keycloak version hides the secret behind **Show data**, reveal
it first.

![Client credentials tab](../images/keycloak-brokering/04-other-realm-client-credentials.png)

### PKCE setting that caused `Missing parameter: code_challenge_method`

Open the client's **Advanced** tab and find **Proof Key for Code Exchange Code
Challenge Method** (some versions label it **PKCE Code Challenge Method**).

For this confidential broker client, leave it **empty/None**. If it is forced
to `S256`, Other Realm requires a PKCE challenge that the Vindegis broker request may
not send and the callback fails with:

```text
error=invalid_request
error_description=Missing parameter: code_challenge_method
```

The error is about the Other Realm client policy, not about a missing user or secret.
Keep PKCE enabled for browser/SPA application clients; only the confidential
broker client should be optional.

If your Vindegis version exposes **Use PKCE** and **PKCE Method** on the identity
provider, enabling PKCE on the Vindegis side is the alternative. Do not weaken
application clients to work around the broker.

![Other Realm client Advanced tab with PKCE method](../images/keycloak-brokering/05-other-realm-client-advanced-pkce.png)

### Expose Other Realm roles to Vindegis (optional)

Only needed if you want to map Other Realm roles into Vindegis roles.

1. Open the `vindegis-broker` client → **Client scopes**.
2. Open the dedicated scope for the client
   (`vindegis-broker-dedicated`).
3. Choose **Add mapper → By configuration → User Realm Role**.
4. Set:
   - Name: `realm-roles`
   - Token Claim Name: `realm_access.roles`
   - Claim JSON Type: `String`
   - Multivalued: ON
   - Add to ID token: ON
   - Add to userinfo: ON
5. Save. This puts the source realm roles into the brokered identity token.

If you prefer group-based access, expose the source groups in a claim (for
example `groups`) and use an **Advanced Group Mapper** in Vindegis instead.

## 3. Add Other Realm as an Identity Provider in Vindegis

1. Switch to **Vindegis** in the realm selector.
2. Open **Identity providers → Add provider**.
3. Choose **OpenID Connect v1.0**.
4. Fill the form with these values:

| Field | Value |
|---|---|
| Alias | `other-realm` |
| Display name | `Login with Other Realm` |
| Discovery endpoint | `https://<KEYCLOAK_HOST>/auth/realms/other-realm/.well-known/openid-configuration` |
| Client ID | `vindegis-broker` |
| Client secret | the secret from Other Realm's Credentials tab |
| Client authentication | `Client secret sent as post` |
| Default scopes | `openid profile email` |
| Sync mode | `IMPORT` initially; use `FORCE` if role/group removals must apply on every login |
| Hide on login page | OFF |
| Enabled | ON |
| Trust email | OFF initially; enable only if Other Realm verifies the address |
| Validate signatures | ON |
| Use JWKS URL | ON |

Use the discovery button/import if your UI offers it; confirm the imported
issuer includes `/auth` when Keycloak is mounted there.

Save the provider. At this point Other Realm users can authenticate, but authorization
in Vindegis is still unset.

## 4. Map Other Realm roles to Vindegis roles

Authentication does not grant application access. Vindegis remains the
authorization authority. Create the target roles first:

1. **Vindegis → Realm roles → Create role**.
2. Create the roles your applications or Vindegis groups use, for example
   `employee`, `manager`, `administrator`.

Then map the source claim to those roles:

1. Open **Identity providers → other-realm → Mappers**.
2. Choose **Add mapper**.
3. Set **Mapper type** to **Claim to Role**.
4. Fill one mapper per role:

| Field | Example |
|---|---|
| Name | `import-employee` |
| Sync mode override | `Import` (or `Force` for removals) |
| Claim | `realm_access.roles` |
| Claim value | `employee` |
| Role | `employee` (Vindegis realm role) |

Repeat for `manager`, `administrator`, and any other role. Mapping is
one-way: Other Realm changes reach Vindegis on the next login; changes in Vindegis do
not update Other Realm.

### Prefer Vindegis groups for service access

For Vindegis service access, groups are usually safer than importing every
source role:

1. In **Access → Keycloak groups**, create a group such as `svc-<service>`.
2. Map the service's `svc-*` roles to the group.
3. Add the federated user to the group after first login, or map Other Realm groups
   to the Vindegis group with an **Advanced Group Mapper**.

This keeps application permissions in Vindegis even when business roles come
from Other Realm.

## 5. Configure First Broker Login

Open **Vindegis → Authentication → first broker login**.

The default flow creates a Vindegis user for an unknown Other Realm identity and links
the account. Review these actions for your policy:

- **Review Profile**: users may be asked to complete missing profile fields. If
  Other Realm already has the required attributes and you do not want the prompt,
  disable this execution only if your policy allows it.
- **Create User If Unique**: keep enabled for automatic registration.
- **Confirm Link Existing Account / Verify Existing Account by Email**: be
  careful. Linking an existing Vindegis account based only on a matching email
  can enable account takeover. Require a verified email or an explicit link
  process, especially because Vindegis also allows direct local login.
- **Trust Email**: keep OFF until you trust Other Realm's email verification. Turning it
  on skips Vindegis email verification for brokered users.

Do not pre-create a Vindegis user with the same username before the first
federated login. Decide the username/email matching policy first.

## 6. Verify the login and authorization

1. Open the Vindegis login page. With **Hide on login page** OFF, it shows the
   **Login with Other Realm** button alongside the local form.
2. Sign in with a Other Realm user that does not exist in Vindegis.
3. Confirm Vindegis creates the user and links the federated identity (the user
   appears in **Users** with a linked identity; no Vindegis password is set).
4. Confirm the target token contains the mapped roles and that Vindegis groups
   grant the expected `svc-*` roles.
5. Call the gateway route with the Vindegis token; it must return 200.
6. Change the password in Other Realm and sign in again; the new password works because
   Other Realm authenticates it. Disable the user in Other Realm and confirm Vindegis login
   stops on the next attempt.
7. With `FORCE` sync, remove a source role and sign in again; confirm the target
   role is removed. Test this before relying on it for sensitive permissions.

### Login page behaviour

- **Hide on login page = OFF** keeps both local and Other Realm login.
- **Default Identity Provider = none** is correct when local login must remain
  available. Do not make Other Realm the default if Vindegis local accounts are needed.
- For automatic redirect, add an **Identity Provider Redirector** execution to
  the Vindegis browser flow and set it to `other-realm`. Test the logout/return path.

## 7. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `Missing parameter: code_challenge_method` on the Vindegis broker callback | Other Realm's `vindegis-broker` client requires PKCE, but the broker request did not send a challenge | Set the Other Realm client's PKCE Code Challenge Method to empty/None for this confidential client; or enable Use PKCE on the Vindegis identity provider if available |
| `Invalid parameter: redirect_uri` | Callback does not match exactly | Use `https://<KEYCLOAK_HOST>/auth/realms/vindegis/broker/other-realm/endpoint`; check `/auth`, realm case, alias and trailing path; no wildcard |
| `Invalid client or Invalid client credentials` | Wrong client, secret, or client authentication mode | Client must be in Other Realm, Client authentication ON, secret copied from Credentials; IdP authentication = client secret sent as post |
| `Account already exists` / link error | First Broker Login tried to link an existing Vindegis account | Do not auto-link by email; use a verified link flow or a unique source identity |
| `Invalid token issuer` | Discovery issuer and browser URL differ (internal vs public host, missing `/auth`) | Set Keycloak hostname/public URL consistently; use the public discovery URL; confirm the IdP issuer includes `/auth` |
| User authenticates but has no access | Role/group mapping is missing | Add the Vindegis group or Claim to Role mapper; verify the source claim; sign in again; use `FORCE` for removals |
| Roles are not removed in Vindegis | `IMPORT` does not remove stale mappings | Use `FORCE` sync and re-test; do not rely on imported roles for critical target permissions |
| Login redirects back with an error, no target user | First Broker Login flow or source client callback failed | Check the Vindegis server log and the browser Network tab for the Other Realm authorization response; verify the client secret and callback |

For the PKCE error specifically, inspect the authorization request in the
browser Network tab. The request to
`/auth/realms/other-realm/protocol/openid-connect/auth` must either include
`code_challenge` and `code_challenge_method=S256`, or Other Realm's client must allow
the request without them.

## 8. One-realm vs two-Keycloak notes

| Setup | What to change |
|---|---|
| Same Keycloak, two realms | Use the same base URL in discovery and callbacks; the source client and target IdP are both on the same server |
| Two Keycloak installations | Create `vindegis-broker` in the source server; expose discovery/JWKS/token endpoints over HTTPS to the target; use each server's public issuer; SSO across the two servers depends on browser sessions and is not automatic |

In both cases Vindegis applications validate **Vindegis** tokens, not Other Realm
tokens. Vindegis owns application roles, groups and gateway routes; Other Realm owns
the source identity and password.

## 9. Screenshot and configuration notes

The screenshots show the Keycloak 26.4 Admin Console with disposable realms
named `other-realm` (display name **Other Realm**) and `vindegis`. The
"temporary admin" development banner was hidden for clarity. They are a visual
map of the fields, not a copy of any live deployment. Replace every hostname,
client ID, secret and realm name with the values from your instance.

If your console uses a different theme/version and a label is not visible, use
the search field or the corresponding page:

- Clients: `Clients → vindegis-broker → Settings / Credentials / Advanced`.
- Identity provider: `Identity providers → other-realm → Settings / Mappers`.
- First broker login: `Authentication → first broker login`.
- Target roles: `Realm roles`.