"""Manifest and mirror loading (manifest/<os>.json, manifest/archive/<os>.json).

Only top-level manifests are supported targets. `manifest/archive/` keeps retired
profiles (currently `arch` and `termux`) for reference: their entry data stays
loadable by explicit name, but they are never enumerated, installed or published
in the catalog.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .messages import t


class ManifestError(Exception):
    pass


def _package_list(value, label: str, field_name: str) -> list[str]:
    """Validate a list of Debian package names used by an aptRepos entry."""
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        raise ManifestError(
            t("manifest.apt_repo_invalid", label, f"{field_name} must be a list")
        )
    packages = [str(item).strip() for item in value if str(item).strip()]
    for package in packages:
        if not APT_PACKAGE_NAME.fullmatch(package):
            raise ManifestError(
                t("manifest.apt_repo_invalid", label, f"invalid package name {package!r}")
            )
    return packages


MANIFEST_DIR = "manifest"
ARCHIVE_DIR = "archive"
MIRROR_STEM = "mirror"

# Repository names become file names under /etc/apt/sources.list.d, so they are
# restricted to what cannot escape the directory or collide with other files.
APT_REPO_NAME = re.compile(r"[a-z0-9][a-z0-9._-]*")
APT_PACKAGE_NAME = re.compile(r"[a-z0-9][a-z0-9+.-]*")
APT_KEYRING_PREFIXES = ("/usr/share/keyrings/", "/etc/apt/keyrings/")


def profiles(repo: Path) -> tuple[str, ...]:
    """Supported targets: top-level manifest/<os>.json, archive excluded."""
    directory = repo / MANIFEST_DIR
    return tuple(
        sorted(
            path.stem
            for path in directory.glob("*.json")
            if path.stem != MIRROR_STEM
        )
    )


def archive_path(repo: Path, os_name: str) -> Path:
    return repo / MANIFEST_DIR / ARCHIVE_DIR / f"{os_name}.json"


def is_archived(repo: Path, os_name: str) -> bool:
    return archive_path(repo, os_name).is_file()


@dataclass
class ConfigEntry:
    name: str
    source: str = ""
    targets: list[str] = field(default_factory=list)
    exclude: list[str] = field(default_factory=list)
    if_missing: bool = False
    when: str = ""


@dataclass
class ScriptEntry:
    name: str
    url: str
    shell: str = ""
    args: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    check: str = ""


@dataclass
class AptRepoEntry:
    """Third-party APT repository, written declaratively.

    The installer writes the keyring and a deb822 ``.sources`` file itself, so a
    manifest never has to run a vendor ``setup_XX.x`` script as root.

    ``provides`` scopes the whole entry to the packages that need it: the repo is
    only added, and ``removes`` only applied, when one of them is requested. That
    keeps a repository declaration from touching a host that does not need it.
    """

    name: str
    key_url: str = ""
    key_path: str = ""
    sources: list[str] = field(default_factory=list)
    provides: list[str] = field(default_factory=list)
    removes: list[str] = field(default_factory=list)


@dataclass
class ReleaseEntry:
    name: str
    repo: str
    asset: str
    metadata: str = ""
    installer: str = ""
    arches: list[str] = field(default_factory=list)
    check: str = ""


class Manifest:
    def __init__(self, repo: Path, os_name: str):
        self.os_name = os_name
        self.path = repo / MANIFEST_DIR / f"{os_name}.json"
        if not self.path.is_file() and is_archived(repo, os_name):
            # Archived profiles stay readable by explicit name so their entry data
            # can still be audited and tested; no code path enumerates them.
            self.path = archive_path(repo, os_name)
        self.data = self._read(self.path)
        # Fail fast: aptRepos entries write root-owned files, so a malformed
        # block must stop the run at load time instead of mid-install.
        self.apt_repos()

    @staticmethod
    def _read(path: Path) -> dict:
        if not path.is_file():
            raise ManifestError(t("manifest.missing", path))
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ManifestError(t("manifest.invalid", path, exc)) from exc
        if not isinstance(data, dict):
            raise ManifestError(t("manifest.invalid", path, "root must be an object"))
        return data

    def array(self, key: str) -> list:
        value = self.data.get(key)
        return value if isinstance(value, list) else []

    def value(self, key: str, default: str = "") -> str:
        value = self.data.get(key, default)
        return "" if value is None else str(value)

    def configs(self) -> list[ConfigEntry]:
        entries: list[ConfigEntry] = []
        for raw in self.array("configs"):
            if not isinstance(raw, dict):
                continue
            name = str(raw.get("name") or "").strip()
            if not name:
                continue
            targets = raw.get("targets")
            if not isinstance(targets, list):
                targets = [raw["target"]] if isinstance(raw.get("target"), str) else []
            exclude = raw.get("exclude")
            entries.append(
                ConfigEntry(
                    name=name,
                    source=str(raw.get("source") or ""),
                    targets=[str(item) for item in targets],
                    exclude=[str(item) for item in exclude] if isinstance(exclude, list) else [],
                    if_missing=bool(raw.get("ifMissing")),
                    when=str(raw.get("when") or ""),
                )
            )
        return entries

    def scripts(self) -> list[ScriptEntry]:
        entries: list[ScriptEntry] = []
        for raw in self.array("scripts"):
            if not isinstance(raw, dict):
                continue
            name = str(raw.get("name") or "").strip()
            url = str(raw.get("url") or "").strip()
            if not name or not url:
                continue
            raw_args = raw.get("args")
            raw_env = raw.get("env")
            entries.append(
                ScriptEntry(
                    name=name,
                    url=url,
                    shell=str(raw.get("shell") or "").strip(),
                    args=[str(item) for item in raw_args] if isinstance(raw_args, list) else [],
                    env=(
                        {str(k): str(v) for k, v in raw_env.items()}
                        if isinstance(raw_env, dict)
                        else {}
                    ),
                    check=str(raw.get("check") or "").strip(),
                )
            )
        return entries

    def apt_repos(self) -> list[AptRepoEntry]:
        raw_entries = self.data.get("aptRepos")
        if raw_entries is None:
            return []
        if not isinstance(raw_entries, list):
            raise ManifestError(
                t("manifest.apt_repo_invalid", self.path.name, "aptRepos must be a list")
            )

        entries: list[AptRepoEntry] = []
        for index, raw in enumerate(raw_entries):
            label = f"{self.path.name}: aptRepos[{index}]"
            if not isinstance(raw, dict):
                raise ManifestError(t("manifest.apt_repo_invalid", label, "entry must be an object"))

            name = str(raw.get("name") or "").strip()
            if not name:
                raise ManifestError(t("manifest.apt_repo_invalid", label, "missing name"))
            if not APT_REPO_NAME.fullmatch(name):
                raise ManifestError(
                    t("manifest.apt_repo_invalid", label, f"name {name!r} must match [a-z0-9._-]")
                )
            label = f"{self.path.name}: aptRepos[{name}]"

            key_url = str(raw.get("keyUrl") or "").strip()
            key_path = str(raw.get("keyPath") or "").strip()
            if bool(key_url) != bool(key_path):
                raise ManifestError(
                    t("manifest.apt_repo_invalid", label, "keyUrl and keyPath must be set together")
                )
            if key_path and not key_path.startswith(APT_KEYRING_PREFIXES):
                raise ManifestError(
                    t(
                        "manifest.apt_repo_invalid",
                        label,
                        f"keyPath must live under {' or '.join(APT_KEYRING_PREFIXES)}",
                    )
                )

            raw_sources = raw.get("sources")
            if isinstance(raw_sources, str):
                raw_sources = [raw_sources]
            if not isinstance(raw_sources, list):
                raise ManifestError(
                    t("manifest.apt_repo_invalid", label, "sources must be a list of lines")
                )
            sources = [str(line) for line in raw_sources if str(line).strip()]
            if not sources:
                raise ManifestError(t("manifest.apt_repo_invalid", label, "sources is empty"))

            removes = _package_list(raw.get("removes"), label, "removes")
            provides = _package_list(raw.get("provides"), label, "provides")
            if not provides:
                raise ManifestError(
                    t(
                        "manifest.apt_repo_invalid",
                        label,
                        "provides is empty; declare which packages this repository is for",
                    )
                )

            entries.append(
                AptRepoEntry(
                    name=name,
                    key_url=key_url,
                    key_path=key_path,
                    sources=sources,
                    provides=provides,
                    removes=removes,
                )
            )
        return entries

    def github_releases(self) -> list[ReleaseEntry]:
        entries: list[ReleaseEntry] = []
        for raw in self.array("githubReleases"):
            if not isinstance(raw, dict):
                continue
            name = str(raw.get("name") or "").strip()
            repo = str(raw.get("repo") or "").strip().strip("/")
            asset = str(raw.get("asset") or "").strip()
            if not name or not repo or not asset:
                continue
            raw_arches = raw.get("arches")
            entries.append(
                ReleaseEntry(
                    name=name,
                    repo=repo,
                    asset=asset,
                    metadata=str(raw.get("metadata") or "").strip(),
                    installer=str(raw.get("installer") or "").strip().lower(),
                    arches=[str(item).strip() for item in raw_arches if str(item).strip()]
                    if isinstance(raw_arches, list)
                    else [],
                    check=str(raw.get("check") or "").strip(),
                )
            )
        return entries


@dataclass
class Mirrors:
    profile: str = ""
    proxy: str = ""
    github_proxies: list[str] = field(default_factory=list)
    npm_registry: str = ""
    pypi_indexes: list[str] = field(default_factory=list)
    go_proxy: str = ""
    scoop_buckets: list[str] = field(default_factory=list)

    @property
    def github_proxy(self) -> str:
        return self.github_proxies[0] if self.github_proxies else ""

    def _github_prefixes(self) -> tuple[str, ...]:
        return (
            "https://github.com/",
            "https://raw.githubusercontent.com/",
            "https://gist.githubusercontent.com/",
        )

    def github(self, url: str) -> str:
        """Primary mirrored URL (or the original when no proxy is set)."""
        return self.github_urls(url)[0]

    def github_urls(self, url: str) -> list[str]:
        """Mirrored URLs in priority order, with the direct upstream last.

        Proxies break in their own ways (403 for git, HTML error pages for
        release assets), so the unproxied URL stays on the list as the final
        attempt instead of becoming unreachable the moment a mirror is chosen.
        """
        if not self.github_proxies or not url.startswith(self._github_prefixes()):
            return [url]
        urls = [prefix.rstrip("/") + "/" + url for prefix in self.github_proxies]
        urls.append(url)
        return urls


def _text(value) -> str:
    if isinstance(value, list):
        value = next((item for item in value if str(item).strip()), "")
    return str(value or "").strip()


def _text_list(value) -> list[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


def _scoop_buckets(value) -> list[str]:
    if isinstance(value, dict):
        return [f"{name} = {url}" for name, url in value.items()]
    return _text_list(value)


def _read_mirror_data(repo: Path) -> dict | None:
    path = repo / "manifest" / "mirror.json"
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _mirrors_from_section(section: dict, data: dict, profile: str) -> Mirrors:
    return Mirrors(
        profile=profile,
        proxy=_text(section.get("proxy")) or _text(data.get("proxy")),
        github_proxies=_text_list(section.get("githubProxy")),
        npm_registry=_text(section.get("npmRegistry")),
        pypi_indexes=_text_list(section.get("pypiIndex") or section.get("pipIndex")),
        go_proxy=_text(section.get("goProxy")),
        scoop_buckets=_scoop_buckets(section.get("scoopBuckets")),
    )


def load_mirrors(repo: Path, profile: str = "") -> Mirrors:
    """Load one mirror profile from manifest/mirror.json.

    Falls back to the flat legacy layout when no "profiles" object exists.
    """
    data = _read_mirror_data(repo)
    if not data:
        return Mirrors()

    profiles = data.get("profiles")
    selected = (profile or str(data.get("profile") or "")).strip()
    if isinstance(profiles, dict):
        if not selected:
            selected = "global" if "global" in profiles else next(iter(profiles), "")
        section = profiles.get(selected) if selected else None
        if not isinstance(section, dict):
            raise ManifestError(t("mirror.profile_missing", selected))
        return _mirrors_from_section(section, data, selected)

    return _mirrors_from_section(data, data, selected)


def load_mirror_profiles(repo: Path) -> tuple[str, dict[str, Mirrors]]:
    """Return (default profile name, {name: Mirrors}) for catalog generation."""
    data = _read_mirror_data(repo)
    if not data:
        return "", {}

    profiles = data.get("profiles")
    if not isinstance(profiles, dict) or not profiles:
        mirrors = load_mirrors(repo)
        name = mirrors.profile or "default"
        return name, {name: mirrors}

    default = str(data.get("profile") or "global")
    if default not in profiles:
        default = "global" if "global" in profiles else next(iter(profiles))

    result = {
        name: _mirrors_from_section(section, data, name)
        for name, section in profiles.items()
        if isinstance(section, dict)
    }
    if default not in result:
        default = next(iter(result))
    return default, result
