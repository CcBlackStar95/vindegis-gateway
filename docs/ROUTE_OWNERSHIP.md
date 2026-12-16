# Route ownership and panel coexistence

The admin panel can manage a JSON route file that also contains routes written
by hand for a standalone gateway. Applying routes from the panel must not delete
those standalone routes.

## Panel-managed and standalone routes

A route is either **panel-managed** or **standalone**:

* A **panel-managed** route is rendered from an endpoint of an enabled service in
  the panel database. The panel may create, change or remove it on the next
  apply.
* A **standalone** route exists only in the JSON route file. The panel never
  touches it unless the operator explicitly adopts it (see below).

Ownership is recorded in a sidecar manifest next to the routes file:

    <routes_path>.managed

For example, when `WEBAPP_GATEWAY_ROUTES_PATH` is `/gateway-config/routes.json`,
the manifest is `/gateway-config/routes.json.managed`. It is runtime state and
must not be committed. In the dev stack both `dev/runtime/gateway/routes.json`
and its `.managed` sidecar are ignored by `.gitignore`; the tracked
`dev/runtime/gateway/routes.example.json` is the standalone seed only. Copy the
example to `routes.json` if the runtime file is missing, then let the panel
write or merge the ignored runtime file.

## Endpoint route names

A panel service owns one route per endpoint while the service is enabled. The
default endpoint's route
name is the service **slug**; an extra endpoint's route name is
`<slug>-<endpoint>` (for example `minio` and `minio-console`). Prefixes are full
public paths and are globally unique, even across services.

The manifest lists every rendered endpoint route name, not just the service
slug. Adding a second endpoint therefore adds a new panel-owned name on the next
apply; renaming or removing an endpoint renames or removes its route. If an extra
endpoint's generated name collides with an existing standalone route, apply
returns `409 route_ownership_conflict` and writes nothing, just like the default
route. Adopting a multi-endpoint service means adopting all of its generated
names in the manifest.

## Manifest format

The manifest is a JSON object with a version and the managed route names only:

```json
{
  "version": 1,
  "names": ["alpha", "beta"]
}
```

* `version` must be `1`.
* `names` is a list of unique, non-empty strings. Route names in the manifest
  refer to entries in the routes file.
* The manifest lists only panel-owned names. A name is never added to it
  automatically because the route happened to exist; adoption is explicit.

## Apply algorithm

An apply validates both files and merges them before writing anything:

1. Read the existing routes file. A missing or empty file means no routes.
2. Read the manifest. A missing manifest means no managed routes
   (`managed = []`), so every existing route is standalone on the first apply.
3. `unmanaged` is every existing route whose name is not in the manifest.
4. Render the panel document from the endpoints of enabled services.
5. If a panel route name equals an unmanaged route name, stop with a conflict.
   Nothing is written, so both the routes file and the manifest stay unchanged.
6. The merged document is `unmanaged` entries in their existing order followed
   by the panel routes.
7. The new manifest contains exactly the panel route names.
8. Write a backup of the existing routes file (and manifest), write the merged
   routes, write the manifest, then run `openresty -t`, reload and check
   `/healthz`.

On a later apply, a name that was panel-managed but is no longer rendered is
removed from the routes file because it is not in `unmanaged`. Standalone
routes remain. The manifest is updated to the new panel names.

Malformed input is refused instead of risking data loss: invalid JSON, a
non-array routes file, non-object entries, missing/non-string/duplicate route
names, or a malformed manifest (bad JSON, wrong version, non-list or invalid
names) all stop the apply before any write. An empty routes file is treated as
no routes.

## Conflicts

A conflict means the panel would overwrite a standalone route with the same
name. Rename either the service in the panel or the standalone route, then apply
again. The API returns `409` with code `route_ownership_conflict` and a
`conflicts` list; the apply is audited as a failure. `/api/gateway/validate`
also returns `409` for ownership conflicts instead of `503`.

## Manual adoption

Adopting a standalone route means giving ownership of that name to the panel.
This is deliberately explicit:

1. Create or import the route as a panel service with the same route name. For
   an extra endpoint, the generated name is `<slug>-<endpoint>`.
2. Add every generated endpoint name to `<routes_path>.managed` (create the file
   with `{"version": 1, "names": ["route-name"]}` if it does not exist).
3. Resolve any other conflict, then apply from the panel.

After adoption, the panel renders that route. Removing the service removes the
route on the next apply. A standalone route that was never adopted stays
untouched across applies.

## Validate

`POST /api/gateway/validate` performs the same parsing, conflict detection and
merge, writes the merged document only long enough to test it with
`openresty -t`, then restores the existing routes file. It does not create or
update the manifest. A failing test still reports the gateway result; malformed
input or a conflict is refused with `409`.

## Backups and rollback

The apply keeps `<routes_path>.bak` for the previous routes file and
`<routes_path>.managed.bak` for the previous manifest. Back up and restore the
routes file and the manifest **together**: restoring only the routes file can
make the next apply disagree about which routes are panel-managed.

If writing the routes, writing the manifest, `openresty -t`, the reload or the
health check fails, both files are restored from the in-memory previous state
(the previous routes file and manifest also have `.bak` copies) and the gateway
is reloaded. A manifest write failure reports a clear gateway error instead of
leaving a half-applied ownership state.

`apply` no longer replaces the whole routes file, so adding the panel to an
existing standalone gateway preserves `assets`, `es`, `tunnel` and any other
route the panel does not own.
