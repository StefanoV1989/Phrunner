# Madosho observer: extra files and nested application boundaries

Decision from 2026-12-19. This is the review contract for the observer checkpoint, not a claim that managed hot deploy has shipped.

## Configuration

`Madosho` is the exact, case-sensitive filename, with no extension. It belongs at the application source root, which need not be the public document root. For the observer profile, put `isekai` at top level and the optional list under `[observer]`:

```toml
isekai = true

[observer]
extra_files = ["www/api/index.php"]
```

Paths in this list are relative to the trusted satellite/observer root, not to the Madosho. For example, `project-a/Madosho` and `www/api/index.php` can be siblings under one satellite; a second project can declare `www/api2/index.php` in its own Madosho. The administrator supplies the allowed root in the server TOML, not in the Madosho:

```toml
[application]
root = "/srv/tenant/project-a"
public = "public"
observer_root = "/srv/tenant"
```

Without `observer_root` observation is confined to the application root and no sibling `extra_files` are available. This setting does not change `public` or the virtual host.

 The observer must never escape that scope or follow symlinks. Watch individual regular files outside the application tree, not their containing tree; an unrelated change in `www` must not reload the app. Track content-replacement events through metadata (file creation, write, deletion, atomic rename and re-creation). The list carries **no routing, execution or Isekai admission authority**: a public script is served by existing HTTP rules, and normal qualification still applies. The observer never executes these files. This checkpoint checks extra file metadata at one-second intervals in the background when the list is nonempty, without rescanning either tree just to check metadata. Normal filesystem events and bounded periodic reconciliation remain in place for the project. Saving the nested Classic boundary before bulk upload avoids an intermediate parent reload while the boundary is not yet present.

## Recursive ownership

Check a child directory's exact `Madosho` before adding its subtree to the parent's watch. An explicit boolean `isekai=true` or `isekai=false` marks an independent boundary; the parent's recursive scan stops there. Only the child's own deployment may observe it as an Isekai app. A child's ordinary writes, or a change from one explicit boolean to the other, do not advance the parent's generation. Adding/removing a boundary can change the parent's watch membership. A Madosho without the boolean is not an application boundary; it may carry local rewrite rules. Do not infer applications from filenames such as `index.php`.

Classic remains the default with no Madosho and needs no declaration to serve ordinary PHP. **For a Classic app nested inside an Isekai app**, add a minimal `Madosho` with `isekai=false` if its writes must not reload the parent. A Classic parent does not need a declaration merely to host a separately configured Isekai child. Extra files cannot be used to take ownership of a file inside another declared application boundary.

## Acceptance

- Change or atomically replace a sibling public wrapper explicitly listed by Project A: only Project A requests a generation change; a neighboring public file and Project B's wrapper do not.
- Put `isekai=false` under `project-a/v2`: V2 changes leave A's generation unchanged. Repeat with an explicit true boundary. A rewrite-only child remains inside A's watch.
- Do not treat the list as URL configuration. Observe filesystem changes only in the background; no Madosho parse, extra-file stat or recursive scan on the HTTP request path.
- Reject invalid or ambiguous observer paths/configuration; do not cut across tenant boundaries. Preserve bounded scanning and existing runtime-write exclusions.
- This observer checkpoint does not itself provide managed automatic application discovery, immutable candidate activation/drain/rollback, or a new routing layout. Do not remove legacy marker or existing reload controls until the managed replacement is separately qualified.
