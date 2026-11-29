# Design

This document captures the rules, conventions, and engineering trade-offs behind SrP-Dotfiles.
[Architecture](architecture.md) explains how the pieces fit together; this file explains *why* they
are shaped that way.

## Core principles

1. **Manifests are the API.** `manifest/<os>.json` is the single source of truth for packages, apps,
   fonts, and configs. Scripts must not hardcode OS-specific package lists.
2. **Select concrete apps, not abstract presets.** Selection is expressed directly as `pkg:`,
   `winget:`, `scoop:`, `font:`, `npm:`, `skill:`, `script:`, and `release:` IDs plus config names. Supporting
   infrastructure (Scoop setup, shell setup, backup creation) is derived automatically from what was
   selected.
3. **Mirrors are configuration.** Network sources live in `manifest/mirror.json` as named profiles
   plus optional per-field overrides. Empty values mean upstream defaults; system OS package managers
   (`pacman`, `apt`, `dnf`, `pkg`, `winget`) are never rewritten — the single exception is an
   `aptRepos` entry, which only *adds* a declared archive (keyring + source file) and is scoped to the
   packages it provides.
4. **The Worker is a thin client.** The web configurator and Worker select IDs and assemble CLI
   flags, but never run installs or maintain their own package lists. All validation stays in
   `scripts/main.py`.
5. **One engine, thin shims.** `install.sh` and `install.ps1` only check Python and locate/refresh
   the repository. Business logic lives in `scripts/`.
6. **Bootstrap must not depend on the repository.** `mirror.json` lives inside the repo, so initial
   fetching uses built-in GitHub mirror probing and Worker archive fallbacks before giving up.
7. **Steps are explicit and resilient.** Zero-argument interactive runs open a brief mode selector
   (defaulting to full auto-install, with step-by-step and configs-only choices), while explicit
   CLI flags bypass the menu. In step-by-step mode every step confirms interactively (`[Y/n/a]`,
   where `a` switches the remaining steps to auto-yes), can be retried, skipped, or aborted, and
   appears in the final audit report. `--dry-run` shows the exact plan with zero side effects.
   Single unavailable or conflicting packages degrade to warnings instead of aborting the whole
   machine setup; only missing config sources or total step failures return non-zero.
8. **One deploy verb: copy.** Every config entry copies its source over the target after archiving
   the previous content to `~/.dotfiles_backup_*`. `ifMissing` is the only guard that skips an
   existing target. No symlinks and no per-app custom deploy scripts.
9. **Stable IDs.** App and config IDs form the contract between the CLI, manifests, and the Worker
   configurator. Renaming or removing an ID requires regenerating `worker/public/catalog.json` and
   updating any affected docs.
10. **Existing state is preserved until it collides.** Nothing already on the machine is deleted or
    rewritten unless the requested package genuinely conflicts with it:

    - Removals are declared (`aptRepos[].removes` covers apt's file collisions) and run only while
      enabling that repository — which happens only when one of its `provides` packages is part of
      the run, so `--apps pkg:zsh` never touches another ecosystem's packages.
    - The `dnf` `--allowerasing` retry only covers packages an enabled repository actually
      provides; a name nothing provides is reported instead of forced.
    - Everything else is an install or an in-place upgrade of the same package name (`nodejs` 20 →
      24 on Debian), which the OS package manager lists in its own transaction summary.

    Adding a step that erases state for convenience — rather than to resolve a conflict — breaks this
    rule and should be rejected in review.

## Rolling `main` model

SrP-Dotfiles tracks `main` continuously without version tags, GitHub Releases, or a manual
changelog:

- Every runtime consumer — `dot.srprolin.com` (Cloudflare Worker), `install.sh` / `install.ps1`, and
  `.github/workflows/deploy.yml` — deploys and fetches directly from `main`.
- Dotfiles evolve via frequent small adjustments (package lists, aliases, tool configs, mirror
  endpoints) where semantic versioning has no downstream consumers.
- Commit history uses Conventional Commits (`feat`, `fix`, `chore`, `docs`) as the authoritative
  change record.

## Layout conventions

- `configs/` — repository files and directories copied onto the target machine.
- `scripts/lib/` — shared Python engine modules (standard library only).
- `manifest/` — per-OS manifests and `mirror.json`.
- `worker/` — Cloudflare Worker router, static configurator assets, and generated `catalog.json`.
- `docs/` — technical documentation (development, architecture, design, reference).

## Precedence rules

- **Config selection**: `--configs` overrides the default (all configs in the OS manifest); `none`
  selects nothing.
- **App selection**: `--apps` overrides the default (all apps in the OS manifest); `none` selects
  nothing.
- **Mirrors & proxy**: `manifest/mirror.json` default `profile` → `--mirror <profile>` →
  `--mirror-<name> <value>` / `--proxy <url>`. Passing `none` clears a single field.

## Extension rules

- Adding or removing an app or config touches only `manifest/<os>.json` (and `configs/` if new) plus
  regenerating `worker/public/catalog.json`.
- Adding a new OS profile touches `manifest/<os>.json`, the `PROFILES` / OS detection code in
  `scripts/lib/platform_info.py` and `scripts/lib/catalog.py`, and any new package-manager branch in
  `scripts/lib/installers.py`.
- Adding or removing user-facing strings in `scripts/lib/messages.py` must keep
  `scripts/tests/test_messages.py` passing (no undefined or orphaned keys).

## Non-goals

- **Cross-package dependency solving**: left to the OS package manager (`pacman`, `apt`, `dnf`,
  `pkg`, `winget`, `scoop`). Manifest package order only determines survival order during
  per-package fallback retries.
- **Executing arbitrary commands from URL parameters**: the Worker and configurator accept only
  whitelisted catalog IDs and documented flags.
- **Storing personal mirror URLs or secrets in the Worker**: custom overrides remain local to
  `manifest/mirror.json` or CLI flags.
- **Cross-platform abstraction for its own sake**: platform-specific branches are encouraged inside
  `installers.py` when OS tooling genuinely differs (for example Windows `PATHEXT` shims, `winget`
  exit codes, or Termux single-font constraints).

## Side effects & persistence

Mirror settings apply to the install process environment and, for a few ecosystems (`pip`, `Go`,
`Scoop`), write user-level configuration so subsequent interactive installs remain fast. Mirror
settings themselves never modify persistent files (`proxy` / `githubProxy` / `npmRegistry`); the only
system-wide writes are the repository files an `aptRepos` entry declares, described below.

| Setting | Mechanism | Persisted to disk |
| :--- | :--- | :--- |
| `proxy` | Process env (`ALL_PROXY`, `HTTP(S)_PROXY`, `npm_config_proxy`) | No |
| `githubProxy` | URL prefix constructed at download time | No |
| `npmRegistry` | Process env + per-call `--registry` flag (no `.npmrc` write) | No |
| `pypiIndex` (env) | `PIP_*` / `UV_*` env vars for the run | No |
| `pypiIndex` (config) | `~/.config/pip/pip.conf` or `%APPDATA%\pip\pip.ini` | **Yes** |
| `goProxy` | `go env -w GOPROXY` (`%APPDATA%\go\env`) when `go` is installed | **Yes** |
| `scoopBuckets` | `scoop bucket rm/add` | **Yes** |

**Asymmetry to be aware of**: persistence runs during any full install (without `-c`) whenever the
active profile sets a value — even if `--apps none` is passed. Switching to an empty profile later
does **not** revert previously written user configs; reset them explicitly when needed:

```bash
pip config unset global.index-url
go env -w GOPROXY=          # or remove $GOENV
scoop bucket rm <name>      # then re-add the upstream bucket
```

### System-wide writes (`aptRepos`)

A manifest-declared APT archive is the one place where the installer writes outside `$HOME`: a
keyring (`/usr/share/keyrings/<repo>.gpg`) and a deb822 source file
(`/etc/apt/sources.list.d/<repo>.sources`). Both are deliberate, auditable files rather than the
effects of a vendor `curl | sudo bash` script:

- The key is downloaded with the active mirror/proxy profile and dearmored in-process, so no `gpg`
  dependency and no shell pipeline runs as root.
- `removes` only touches packages whose files collide with the archive's, and only when they are
  actually installed (`dpkg-query` probe), because `dpkg` refuses to overwrite an owned path such as
  Debian's `/usr/bin/npm`.
- Undo is a file delete plus `apt-get remove` of the packages installed from that archive; nothing
  is written to `/etc/apt/apt.conf.d`, `/etc/apt/preferences`, or pinning files.

## Engineering trade-offs

- **Python 3.9+ requirement vs pure shell**: requires Python upfront on bare machines, but eliminates
  maintaining parallel Bash and PowerShell business logic and drops Node.js as a runtime dependency.
- **Copy-only deployment vs symlinks**: requires re-running `./install.sh -c` to push repo edits to
  `$HOME`, in exchange for deployed machines never breaking if the clone is moved, deleted, or
  edited, and eliminating Windows symlink privilege friction.
- **App-level IDs vs preset bundles**: produces longer CLI commands when selecting many items
  manually, but keeps the web configurator and CLI 100% transparent and honest.
- **Route-based Worker deployment vs `workers.dev`**: requires a Cloudflare zone and proxied DNS
  record (`dot.srprolin.com`), while giving a clean domain and avoiding public `workers.dev`
  exposure.
- **System packages before version managers**: `nvm`/`fnm` keep every Node version in `$HOME`, but
  `npm install -g` runs through `sudo` here and non-interactive consumers (`ssh host pi`, `systemd`
  `User=` units, agent workers) never source a shell rc, so a shell-managed Node is invisible to
  exactly the processes that need it. Pinning distro packages (`nodejs24-bin` + `-npm-bin`, the RPM
  alternatives that own `/usr/bin/node` and `/usr/bin/npm`) or a declared archive (`aptRepos` →
  `node_24.x` on Debian) keeps one Node on `PATH` for interactive and non-interactive callers alike;
  multi-version switching stays a local, optional concern.
- **`--allowerasing` only as a retry, never as the default**: a pinned alternative is uninstallable
  while the distro's stream selector (`nodejs`, `nodejs-npm`) is still installed, since the selector
  exists to conflict with it. Retrying just the packages that failed — after the plain
  `--skip-broken` attempt and with the removals printed — converges such hosts without letting the
  first attempt silently erase unrelated conflicting packages.
- **Declared keyring + sources vs vendor setup script**: costs the manifest an extra block and the
  installer a dearmor helper, but removes root execution of a remote script, makes the change
  reviewable in a diff, and turns a failed install into a non-zero exit instead of a half-written
  `/etc`.
- **No root execution**: refusing `root`/`sudo` by default adds an env flag (`SRP_ALLOW_ROOT=1`) for
  Docker/CI use, while preventing accidental deployments into `/root` or root-owned files in `$HOME`.
  Elevation stays per command (`sudo apt-get`, `sudo install`), never for the whole run.
