# Reference

Complete CLI flags, ID grammar, manifest/mirror/catalog schemas, font specs, Worker routes,
bootstrap behavior, and CI/CD operational contracts.

## CLI

```bash
./install.sh [-c] [-y] [--os NAME] [--dry-run]
             [--apps IDS] [--configs NAMES] [--mirror NAME]
             [--mirror-NAME VALUE] [--proxy URL] [--catalog]
```

| Flag | Notes |
| :--- | :--- |
| `-c, --config` | Deploy configs only; skip package/font/mirror-persistence steps |
| `-y, --yes` | Approve all steps automatically; required when stdin is not a TTY |
| `--os` | Override auto-detection: `debian` / `fedora` / `windows`. `arch` and `termux` are archived and rejected with an error |
| `--dry-run` | Print the execution plan without side effects |
| `--apps` | Comma-separated app IDs, or `none` to skip all apps |
| `--configs` | Comma-separated config names, or `none` to skip all configs |
| `--mirror` | Select a profile key from `manifest/mirror.json` (`global`, `cn`) |
| `--mirror-<name>` | Override a single field (`github`, `npm`, `pypi`, `go`, `scoop`); `none` clears it |
| `--proxy` | `host:port` (scheme auto-probed) or explicit proxy URL; `none` clears it |
| `--catalog` | Print the resolved OS catalog as JSON and exit |

List flags (`--apps`, `--configs`, `--mirror-*`) accept comma-separated values. Because PowerShell
parses an unquoted `a,b` as an array, the configurator always quotes list values
(`--apps "a,b"`), and the CLI accepts both comma-separated and space-separated forms for hand-typed
commands.

### Interactive startup menu

When invoked with **no CLI arguments** on a TTY (including `curl -fsSL https://dot.srprolin.com | sh`
and `irm https://dot.srprolin.com | iex`), `scripts/main.py` prompts for the run mode before
executing any step:

| Choice | Equivalent |
| :--- | :--- |
| `1` *(default / Enter)* | Full install & config deploy with `-y` |
| `2` | Full install & config deploy, step-by-step (`[Y/n/a]`; `a` enables `-y` for remaining steps) |
| `3` | Deploy configs only with `-c -y` |
| `4` | Deploy configs only, step-by-step (`-c`) |
| `q` | Quit without making changes |

Passing any CLI flag skips the menu and executes directly. Without a TTY (headless CI/containers),
`-y` or `--dry-run` is still required.

## App and config IDs

| ID pattern | Manifest source |
| :--- | :--- |
| `pkg:<name>` | Unix `packages` |
| `winget:<id>` | Windows `wingetPackages` |
| `scoop:<name>` | Windows `scoopPackages` |
| `font:<name>` | `fonts` (all platforms) |
| `npm:<name>` | `npmGlobals` |
| `skill:<item>` | `skillsAdd` |
| `script:<name>` | `scripts` (standalone official install scripts) |
| `release:<name>` | `githubReleases` (GitHub Release package installers such as `.rpm` / `.deb`) |
| `<name>` | Config entry `name` (`--configs` only) |

## Manifest schema

Located in `manifest/<os>.json` (`debian`, `fedora`, `windows`). Retired profiles live in
`manifest/archive/<os>.json` (`arch`, `termux`): they stay loadable by explicit name for reference
and tests, but no installer, catalog or Worker path enumerates them, and `--os` rejects them.

| Key | Type | Platform |
| :--- | :--- | :--- |
| `packageManager` | string | Unix: `apt` / `dnf` (`pacman` / `pkg` only in archived profiles) |
| `packages` | string[] | Unix |
| `aptRepos` | object[] | Debian |
| `copr` | string[] | Fedora |
| `fonts` | string[] | All |
| `npmGlobals` | string[] | All |
| `skillsAdd` | string[] | All |
| `scripts` | object[] | All |
| `githubReleases` | object[] | Unix |
| `configs` | object[] | All |
| `wingetPackages` | string[] | Windows |
| `scoopPackages` | string[] | Windows |

### APT repositories

`aptRepos` declares third-party archives declaratively: the installer downloads the signing key,
converts ASCII armor to a binary keyring itself, and writes a deb822 `.sources` file. No vendor
`setup_XX.x` script runs as root, and the whole change is two files under `/etc` that a delete
reverts.

| Field | Required | Meaning |
| :--- | :--- | :--- |
| `name` | yes | File stem under `/etc/apt/sources.list.d`; must match `[a-z0-9._-]` |
| `sources` | yes | Lines written verbatim to `<name>.sources` (deb822 format) |
| `keyUrl` | with `keyPath` | Signing key URL; ASCII armor is decoded, so `gpg` is not required |
| `keyPath` | with `keyUrl` | Keyring destination; must live under `/usr/share/keyrings/` or `/etc/apt/keyrings/` |
| `provides` | yes | Packages this archive is for; the entry (and its `removes`) applies only when one of them is part of the run |
| `removes` | no | Installed distro packages removed first, for file collisions with this archive's packages |

Repositories are written **before** the `packages` step, so the `apt-get update` inside that step
already sees the new archive. `provides` is the scope guard: `--apps pkg:zsh` neither adds the archive
nor removes anything, while `--apps pkg:nodejs` does both. Re-running with both files unchanged logs
`already configured` and skips them; on non-`apt` profiles the step is a no-op. Entries are validated
at manifest load, so a malformed block fails the run instead of writing root-owned files mid-install.

`removes` is conflict-driven, never tidying: a package is dropped only if it is installed *and* its
files collide with the archive's. The generated deb822 file plus keyring are the only persisted
state, and deleting them reverts the change.

`manifest/debian.json` uses this for Node.js: Debian 13 ships Node 20.19.2 while `pi` requires
`>=22.19.0`, so the `nodesource` entry points at `node_24.x` and `removes: ["npm"]` drops Debian's
separate `npm`, whose `/usr/bin/npm` would collide with the npm bundled in NodeSource's `nodejs`.

Fedora needs no third-party archive: current releases carry versioned packages, so
`manifest/fedora.json` pins `nodejs24-bin` + `nodejs24-npm` + `nodejs24-npm-bin`. `npm` is not a package
name there at all (it comes from `nodejs*-npm`), and the `-bin` packages are the RPM
alternatives that own `/usr/bin/node` and `/usr/bin/npm`, so installing them switches the host to
node-24 / npm 11. A host that still carries Fedora's `nodejs` / `nodejs-npm` stream selectors
conflicts with those alternatives on purpose, which is why the `dnf` branch retries whatever is still
missing with `--allowerasing`: the selectors get replaced instead of silently leaving the host on the
old stream.

### Package order

Unix `packages` arrays are ordered dependency-first because failed batch installs fall back entry by
entry in manifest order (per-package retry for `apt`/`pacman`/`pkg`, `--skip-broken` for `dnf`,
then a `--allowerasing` retry for whatever `dnf` still did not install):

1. Base toolchain and network primitives: `git`, `curl`, `unzip`, `file`, `base-devel`/`clang`/`make`.
2. Shell and plugins: `zsh`, then `zsh-autosuggestions` and `zsh-syntax-highlighting`.
3. Runtimes and package managers: `python3`, `python3-pip` before `pipx`, `nodejs` (or the pinned
   `nodejs24-bin` / `nodejs24-npm` / `nodejs24-npm-bin` set) before any `npm` global, `uv`.
4. CLI tools: `ripgrep`, `fd`, `bat`, `eza`, `zoxide`, `fzf`, `jq`, `gh`, `lazygit`, …
5. Media and archive tools: `ImageMagick`, `poppler`, `ffmpeg`, `sox`, `chafa`, `mediainfo`,
   `7zip`, `unar`, `exiftool`.
6. Applications (providers before consumers): `zathura` before `zathura-pdf-poppler`, `yazi`, `vim`,
   `tmux`, `fastfetch`, `btop`, clipboard tools.

OS package managers still resolve dependencies themselves; the ordering ensures providers succeed
before consumers when an unrelated package in the batch is unavailable or conflicts with an
installed replacement.

### Config entry

| Field | Required | Meaning |
| :--- | :--- | :--- |
| `name` | yes | Stable config ID exposed to `--configs` and `/config` |
| `source` | yes | Repository-relative file or directory path, normally `configs/...` |
| `target` / `targets` | yes | One destination path or a list of destination paths |
| `exclude` | no | Top-level entry names inside a source directory to skip |
| `ifMissing` | no | When `true`, skip deployment if the target already exists |
| `when` | no | Path guard; skip deployment when this path does not exist |

Path placeholders expanded at runtime: `~`, `%APPDATA%`, `%LOCALAPPDATA%`, `$SCOOP`, `$PROFILE`.

#### Coding-agent configs

`configs/claude`, `configs/codex`, and `configs/agy` deploy whole user-scope files
(`~/.claude/settings.json`, `~/.codex/config.toml`, `~/.gemini/antigravity-cli/settings.json`)
for Windows and Fedora. They follow `pi`: no `ifMissing`, so the repository copy wins and the
previous file is backed up to `~/.dotfiles_backup_*`.

Keys that cannot be expressed portably stay out of these files:

- Claude Code `permissions.defaultMode` only takes effect from user or managed settings (never from
  project/local), which is exactly where it is deployed. Project trust (`hasTrustDialogAccepted`)
  and accepted MCP servers under legacy paths live in `~/.claude.json`, not here.
- Codex `projects.<path>.trust_level` is per absolute path with no wildcard; the file documents the
  table you add by hand.
- Antigravity `trustedWorkspaces` is a list of absolute folders the CLI fills in when it asks; the
  deployed file instead allow-lists every action (`command(*)`, `read_file(*)`, ...) and enables
  `allowNonWorkspaceAccess`.

#### Editor configs

`configs/vim/vimrc` stays the single source for options, the hand-written palette and keymaps, and is
deployed to `~/_vimrc` (Windows) or `~/.vimrc`. `configs/nvim/` adds Neovim on top of it: `init.lua`
sources the deployed vimrc first, then applies Neovim-only overrides and boots `lazy.nvim`
(`lua/lazysetup.lua`) with specs under `lua/plugins/`. The plugin set is deliberately small
(lualine, which-key, telescope, gitsigns, mini.pairs); LSP and treesitter wait until the Neovim
versions on Debian, Fedora and Windows can be pinned together.

Targets: `%LOCALAPPDATA%/nvim` on Windows, `~/.config/nvim` elsewhere. Plugin data lives under
`stdpath("data")`, so redeploying the config directory only resets `lazy-lock.json`.

#### Herdr Desktop recipe

`configs/herdr-app/RECIPE.md` deploys as a single file to `~/.config/herdr-app/RECIPE.md` on
Windows and Fedora (next to `script:herdr-app`). Deploying a single file avoids replacing
`~/.config/herdr-app/` as a directory, which holds Herdr's runtime socket, state files, and shipped
mods. Rather than vendoring third-party mods or freezing a cloned `layouts/custom.json`, the recipe
instructs a Herdr agent to install `better-sidebar`, `better-files`, `better-changes`, and optional
`better-icons` from `munza/herdr-mods`, plus `sftp` from `RolinShmily/herdr-sftp`, clone the
installed release's shipped `main` layout to `custom`, wire the sidebar and right-panel switcher
plus `sftp` child, drop `main`'s `panel.hidden: true` and the extra root-level `better-changes` block
the first-seen mod docking adds, and leave `settings.json` and `keys.json` untouched.

### Script entry

Declared in `scripts` for tools installed via official upstream scripts (for example `herdr-core`, `herdr-app`, `agy`, `tailscale`, and `magpie`):

| Field | Required | Meaning |
| :--- | :--- | :--- |
| `name` | yes | Stable app ID exposed as `script:<name>` |
| `url` | yes | Upstream install script URL (downloaded via `net.download` with `githubProxy` fallback and HTML error-page rejection) |
| `shell` | no | Interpreter (`sh`/`bash` on Unix, default `sh`; `powershell`/`pwsh` on Windows, default `powershell` with `-ExecutionPolicy Bypass -File`) |
| `args` | no | Extra arguments forwarded to the downloaded script |
| `env` | no | Extra environment variables merged with active proxy variables |
| `check` | no | Command name or path guard; skip installation when already present |

### GitHub release entry

Declared in `githubReleases` for packages distributed as GitHub Release assets rather than an OS repository (for example, an upstream `.rpm` or `.deb` release):

| Field | Required | Meaning |
| :--- | :--- | :--- |
| `name` | yes | Stable app ID exposed as `release:<name>` |
| `repo` | yes | GitHub `owner/repo` slug |
| `asset` | yes | Glob pattern matching the release asset filename (for example `Paseo-*-x86_64.rpm`) |
| `metadata` | no | Release metadata file under `releases/latest/download/<metadata>` (for example `latest-linux.yml`) used to resolve the asset filename and optional `sha512` through `githubProxy` before falling back to the GitHub Releases API |
| `installer` | no | Package installer (`dnf` or `apt`; inferred from `.rpm` / `.deb` when omitted) |
| `arches` | no | Allowed `platform.machine()` values; skip with a warning on unsupported architectures |
| `check` | no | Command name or path guard; skip installation when already present |

## Mirror schema

Defined in `manifest/mirror.json`:

```json
{
  "proxy": "",
  "profile": "global",
  "profiles": {
    "global": {
      "scoopBuckets": [
        "extras = https://github.com/ScoopInstaller/Extras",
        "nerd-fonts = https://github.com/matthewjberger/scoop-nerd-fonts",
        "magpie = https://github.com/yetone/magpie-releases"
      ]
    },
    "cn": {
      "githubProxy": [
        "https://gh-proxy.com/",
        "https://gh-proxy.org/",
        "https://proxy.269601.xyz/"
      ],
      "npmRegistry": "https://registry.npmmirror.com",
      "pypiIndex": [
        "https://pypi.tuna.tsinghua.edu.cn/simple",
        "https://mirrors.ustc.edu.cn/pypi/simple"
      ],
      "goProxy": "https://goproxy.cn,direct",
      "scoopBuckets": [
        "main = https://mirror.nju.edu.cn/git/scoop-main.git",
        "extras = https://mirror.nju.edu.cn/git/scoop-extras.git",
        "versions = https://mirror.nju.edu.cn/git/scoop-versions.git",
        "nerd-fonts = https://mirror.nju.edu.cn/git/scoop-nerd-fonts.git/",
        "dorado = https://github.com/chawyehsu/dorado",
        "magpie = https://github.com/yetone/magpie-releases"
      ]
    }
  }
}
```

| Field | Type | Applies to |
| :--- | :--- | :--- |
| `githubProxy` | string[] | GitHub releases, raw scripts, `git clone`, GitHub Scoop buckets; tried in order with direct GitHub retained as final fallback |
| `npmRegistry` | string | `npm` / `npx` (`npm_config_registry` + `--registry`) |
| `pypiIndex` | string or string[] | `pip` and `uv` (first entry = primary index, remaining = extra indexes) |
| `goProxy` | string | `GOPROXY` (supports Go syntax such as `...,direct`) |
| `scoopBuckets` | string[] or object | Scoop buckets on Windows (`name = url`) |

- **Precedence**: `manifest/mirror.json` default `profile` → `--mirror` → `--mirror-*` / `--proxy`.
- **Proxy handling**: top-level `proxy` (or `--proxy`) applies across downloads independent of the
  selected profile. When passed as `host:port`, the installer probes the port once and selects
  `socks5://` if it answers a SOCKS5 greeting, otherwise `http://`. Explicit schemes (`http://`,
  `https://`, `socks5h://`, …) are kept verbatim. Because `npm` and `winget` do not support SOCKS,
  an `http://` mixed port is the safest choice.
- **Scoop note**: Scoop does not support path-prefix mirrors; when `githubProxy` or `proxy` is set,
  Windows downloads Maple fonts directly instead of through Scoop.
- **aria2 note**: Scoop runs aria2 with `--no-conf`, so `~/.aria2/aria2.conf` is never read. The
  installer writes the downloader settings through `scoop config` and merges `--async-dns=false` into
  `aria2-options` (keeping any existing flags). aria2's bundled c-ares resolver times out on hosts
  whose DNS only answers through the OS resolver — split DNS, TUN/fake-IP VPNs, Tailscale — while
  `curl` and `--async-dns=false` resolve normally. Set it by hand on an existing Scoop:
  `scoop config aria2-options "--async-dns=false"` (merge with your current value, do not replace it).

Environment variables exported during installation:

```text
ALL_PROXY, HTTP_PROXY, HTTPS_PROXY, http_proxy, https_proxy, npm_config_proxy
PIP_INDEX_URL, PIP_EXTRA_INDEX_URL
UV_INDEX_URL, UV_DEFAULT_INDEX, UV_EXTRA_INDEX_URL
GOPROXY
npm_config_registry
```

See [Design](design.md#side-effects--persistence) for which mirror settings persist to disk and how
to revert them.

## Deployment durability

- Configs are copied into place; existing files or directories are moved to `~/.dotfiles_backup_*`
  before replacement.
- Legacy symlinks and hard-linked targets are unlinked first so deployed files never share inodes
  with the repository.
- A missing `source` fails the step and causes the installer to exit non-zero.
- On Unix, the zsh module tree (`env`, `omz`, `git`, `aliases`, `tools`, `os/`) is copied to
  `~/.config/srp-dotfiles/zsh`, so `~/.zshrc` continues working if the repository clone is moved or
  deleted. Selecting `zshrc` deploys `zsh-modules` automatically.
- `~/.zshrc` resolves its module tree in order: `~/.config/srp-dotfiles/zsh`, `ZSH_DOTFILES_DIR`,
  a symlinked `~/.zshrc`, `~/.srp-dotfiles`, `~/.dotfiles`, and `~/Projects/dotfiles`.
- `~/.config/srp-dotfiles/zsh` is fully managed and replaced on every deploy; put machine-local
  overrides in `~/.config/srp-dotfiles/local.zsh` or `~/.zshrc.local`.

## Login shell & root guard

- The installer refuses to start as `root` or under `sudo` (unless `SRP_ALLOW_ROOT=1` for containers
  and CI) so configs are never deployed into `/root` or written with root ownership in `$HOME`.
- The login-shell step appends `zsh` to `/etc/shells` when missing, targets `SUDO_USER` if invoked
  through sudo, compares real paths (`/bin/zsh` vs `/usr/bin/zsh`), and prints the exact `chsh`
  command if the change is refused.

Manual fallback:

```sh
sudo chsh -s "$(command -v zsh)" "$USER"
getent passwd "$USER" | cut -d: -f7
```

## Fonts

| ID | Source | License | Platform | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `MapleMono-NF-CN` | `subframe7536/maple-font` latest release | SIL OFL 1.1 | Unix, Windows, Termux | Terminal font; Scoop fallback on Windows |
| `Inter` | `rsms/inter` v4.1 | SIL OFL 1.1 | Unix, Windows | Latin UI font; direct GitHub download |
| `SourceHanSansSC` | `adobe-fonts/source-han-sans` 2.005R (SC OTF) | SIL OFL 1.1 | Unix, Windows | CJK UI font (~95 MB download) |

Termux installs only `MapleMono-NF-CN` because it supports a single `~/.termux/font.ttf`. Font
downloads respect `githubProxy` and `proxy`; individual download failures are reported as warnings
and do not abort the run.

## Worker

Deployed on route `dot.srprolin.com/*` via `worker/wrangler.toml`.

### Routes

| Path | Response | Caching |
| :--- | :--- | :--- |
| `/` | `install.ps1` for Windows/PowerShell UA, `install.sh` otherwise (`?os=windows` / `?os=unix` overrides) | `no-store` (60s upstream bucket) |
| `/install.sh`, `/install.ps1` | Explicit bootstrap script | `no-store` (60s upstream bucket) |
| `/config` | Static HTML configurator (`worker/public/config.html`) | `max-age=300` |
| `/api/catalog` | Static catalog JSON (`worker/public/catalog.json`) | `max-age=300` |
| `/repo.tar.gz`, `/repo.zip` | Upstream `main` repository archive from `codeload.github.com` | `max-age=300` |
| `/health` | Plain text `ok` | `max-age=300` |

### Catalog JSON (schema 8)

Generated by `scripts/gen_catalog.py` into `worker/public/catalog.json` (same per-OS schema as
`scripts/main.py --catalog`):

```json
{
  "schema": 8,
  "catalogs": {
    "debian": {
      "apps": [{ "id": "pkg:git", "source": "apt", "name": "git", "label": "git" }],
      "configs": [{ "id": "zshrc", "label": "zshrc" }],
      "mirrors": {
        "default": "global",
        "proxy": "",
        "fields": [{ "id": "github", "label": "GitHub proxy", "type": "list" }],
        "profiles": { "global": {}, "cn": {} }
      }
    }
  }
}
```

`python scripts/gen_catalog.py --check` fails whenever `worker/public/catalog.json` is out of date.

## Bootstrap

`install.sh` / `install.ps1` fetch the repository before `mirror.json` is available:

1. `git clone --depth=1` from `SRP_REPO_URL` when set; otherwise GitHub via `SRP_GH_PROXY`, built-in
   prefixes (`gh-proxy.com`, `gh-proxy.org`, `proxy.269601.xyz`), then direct GitHub. Each mirror
   prefix is probed briefly before cloning.
2. When `git` is unavailable or every clone fails: download an archive from `<origin>/repo.tar.gz`
   (or `/repo.zip` on Windows), then `SRP_REPO_TARBALL`, then GitHub `codeload` (direct and through
   the same prefixes).
3. If every candidate fails, exit `1` and print manual retry commands.

Runtime hand-off details:
- `install.sh` reattaches `stdin` to `/dev/tty` when piped (`curl ... | sh`) and a controlling
  terminal is available, enabling the interactive menu without breaking headless CI where `/dev/tty`
  cannot be opened.
- `install.ps1` wraps its body in `& { ... } @args`, preventing `$ErrorActionPreference`, variables,
  and helper functions from leaking into the caller's shell under `irm ... | iex` while still
  forwarding `@args` and preserving `$PSScriptRoot` for local runs.

### Environment variables

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `SRP_REPO_URL` | GitHub HTTPS URL | Override the Git clone URL |
| `SRP_GH_PROXY` | *(empty)* | Extra GitHub proxy prefix tried before the built-in list |
| `SRP_REPO_TARBALL` | *(empty)* | Explicit repository archive URL |
| `SRP_REPO_REF` | `main` | Branch or ref to fetch |
| `SRP_DOTFILES_DIR` | `~/.srp-dotfiles` | Explicit checkout directory (`explicit` mode) |
| `SRP_INSTALL_ORIGIN` | `https://dot.srprolin.com` | Worker base URL for archive fallback |
| `SRP_ALLOW_ROOT` | *(unset)* | Set to `1` to bypass the root guard (containers/CI only) |
| `PYTHON` | `python3` | Python interpreter override for `install.sh` |

## CI/CD

| Workflow | Trigger | Result |
| :--- | :--- | :--- |
| `.github/workflows/test.yml` | Push to `main`, pull requests | Python 3.9/3.12 compile & unit tests, catalog check, CLI dry-runs, `sh -n` & PowerShell parse check, Worker syntax & route tests |
| `.github/workflows/deploy.yml` | Push to `main` touching `worker/**`, `scripts/**`, `manifest/**`, or `deploy.yml`; manual dispatch | Catalog check, Worker tests, Wrangler 4 deploy, post-deploy smoke test (`/health`, `/config`, `/api/catalog`) |

Required secrets: `CLOUDFLARE_API_TOKEN` (`Workers Scripts:Edit`, `Workers Routes:Edit`, `Zone:Read`
for `srprolin.com`), `CLOUDFLARE_ACCOUNT_ID`.

## Local verification commands

```bash
python -m compileall -q scripts
python -m unittest discover -s scripts/tests -v
python scripts/gen_catalog.py --check
node --check worker/index.js
node --check worker/public/app.js
node worker/test.mjs
sh -n install.sh
```
