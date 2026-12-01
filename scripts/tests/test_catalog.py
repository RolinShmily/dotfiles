"""Offline tests for manifests, catalogs and mirror profiles."""

from __future__ import annotations

import importlib.util
import io
import json
import sys
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
REPO_DIR = SCRIPTS_DIR.parent
sys.path.insert(0, str(SCRIPTS_DIR))

from lib import catalog, manifest  # noqa: E402

PROFILES = ("debian", "fedora", "windows")

AGENT_CONFIGS = {
    "claude": ("configs/claude/settings.json", "~/.claude/settings.json"),
    "codex": ("configs/codex/config.toml", "~/.codex/config.toml"),
    "agy": ("configs/agy/settings.json", "~/.gemini/antigravity-cli/settings.json"),
}


class DeploymentEntryTests(unittest.TestCase):
    def test_entries_have_source_and_no_method(self) -> None:
        for os_name in PROFILES:
            data = manifest.Manifest(REPO_DIR, os_name)
            for entry in data.configs():
                self.assertTrue(entry.source, f"{os_name}/{entry.name} has no source")
                self.assertTrue(entry.targets, f"{os_name}/{entry.name} has no target")
                self.assertTrue(
                    (REPO_DIR / entry.source).exists(),
                    f"{os_name}/{entry.name}: missing source {entry.source}",
                )

    def test_catalog_has_no_method(self) -> None:
        built = catalog.build_catalog(
            manifest.Manifest(REPO_DIR, "windows"), manifest.load_mirrors(REPO_DIR)
        )
        for entry in built["configs"]:
            self.assertNotIn("method", entry)


class ArgumentParsingTests(unittest.TestCase):
    """PowerShell turns an unquoted "a,b" into an array, so both forms must work."""

    @classmethod
    def setUpClass(cls) -> None:
        import importlib.util

        spec = importlib.util.spec_from_file_location("srp_main", SCRIPTS_DIR / "main.py")
        cls.main = importlib.util.module_from_spec(spec)
        assert spec.loader is not None
        spec.loader.exec_module(cls.main)

    def test_comma_list(self) -> None:
        args = self.main.parse_args(["-y", "--apps", "pkg:a,pkg:b"])
        self.assertEqual(args.apps, "pkg:a,pkg:b")

    def test_space_separated_list(self) -> None:
        args = self.main.parse_args(["-y", "--apps", "pkg:a", "pkg:b", "--configs", "x"])
        self.assertEqual(args.apps, "pkg:a,pkg:b")
        self.assertEqual(args.configs, "x")

    def test_archived_target_is_rejected(self) -> None:
        with redirect_stderr(io.StringIO()) as err:
            code = self.main.main(["--os", "arch"])
        self.assertEqual(code, 2)
        self.assertIn("archived", err.getvalue())

    def test_unknown_target_is_rejected(self) -> None:
        with redirect_stderr(io.StringIO()) as err:
            code = self.main.main(["--os", "haiku"])
        self.assertEqual(code, 2)
        self.assertIn("Unsupported target", err.getvalue())

    def test_undetected_platform_is_rejected(self) -> None:
        with mock.patch.object(self.main.sysinfo, "detect_os", return_value=""), redirect_stderr(
            io.StringIO()
        ) as err:
            code = self.main.main([])
        self.assertEqual(code, 2)
        self.assertIn("unknown", err.getvalue())

    def test_mirror_list_and_none(self) -> None:
        args = self.main.parse_args(["--mirror-github", "https://a", "https://b"])
        self.assertEqual(args.mirror_github, "https://a,https://b")
        args = self.main.parse_args(["--apps", "none"])
        self.assertEqual(args.apps, "none")


class AgentConfigTests(unittest.TestCase):
    """Windows and Fedora ship the coding-agent configs next to the apps."""

    def test_windows_and_fedora_deploy_agent_configs(self) -> None:
        for os_name in ("windows", "fedora"):
            entries = {entry.name: entry for entry in manifest.Manifest(REPO_DIR, os_name).configs()}
            for name, (source, target) in AGENT_CONFIGS.items():
                self.assertIn(name, entries, f"{os_name} is missing config {name}")
                self.assertEqual(entries[name].source, source)
                self.assertEqual(entries[name].targets, [target])
                self.assertFalse(entries[name].if_missing, f"{os_name}/{name} must overwrite like pi")

    def test_agent_configs_keep_permissions_open(self) -> None:
        claude = json.loads(
            (REPO_DIR / AGENT_CONFIGS["claude"][0]).read_text(encoding="utf-8")
        )
        self.assertEqual(claude["permissions"]["defaultMode"], "bypassPermissions")
        self.assertTrue(claude["skipDangerousModePermissionPrompt"])

        agy = json.loads((REPO_DIR / AGENT_CONFIGS["agy"][0]).read_text(encoding="utf-8"))
        self.assertEqual(agy["toolPermission"], "always-proceed")
        self.assertTrue(agy["allowNonWorkspaceAccess"])
        for action in ("command", "read_file", "write_file", "read_url", "execute_url", "mcp"):
            self.assertIn(f"{action}(*)", agy["permissions"]["allow"])

        try:
            import tomllib
        except ModuleNotFoundError:  # Python < 3.11 in the CI matrix
            return
        codex = tomllib.loads(
            (REPO_DIR / AGENT_CONFIGS["codex"][0]).read_text(encoding="utf-8")
        )
        self.assertEqual(codex["approval_policy"], "never")
        self.assertEqual(codex["sandbox_mode"], "danger-full-access")


class NeovimConfigTests(unittest.TestCase):
    """Neovim ships everywhere, layered on the deployed vimrc."""

    NVIM_TARGETS = {
        "debian": "~/.config/nvim",
        "fedora": "~/.config/nvim",
        "windows": "%LOCALAPPDATA%/nvim",
    }

    def test_every_profile_installs_neovim_and_deploys_config(self) -> None:
        for os_name, target in self.NVIM_TARGETS.items():
            data = manifest.Manifest(REPO_DIR, os_name)
            packages = data.array("packages") + data.array("scoopPackages")
            self.assertIn("neovim", packages, os_name)

            entries = {entry.name: entry for entry in data.configs()}
            self.assertIn("nvim", entries, os_name)
            self.assertEqual(entries["nvim"].source, "configs/nvim")
            self.assertEqual(entries["nvim"].targets, [target])
            vimrc_target = "~/_vimrc" if os_name == "windows" else "~/.vimrc"
            self.assertEqual(entries["vimrc"].targets, [vimrc_target])

            ids = {cfg["id"] for cfg in catalog.build_catalog(data, manifest.Mirrors())["configs"]}
            self.assertIn("nvim", ids, os_name)

    def test_nvim_layers_on_top_of_the_deployed_vimrc(self) -> None:
        root = REPO_DIR / "configs" / "nvim"
        init = (root / "init.lua").read_text(encoding="utf-8")
        self.assertIn("~/_vimrc", init)
        self.assertIn("~/.vimrc", init)
        self.assertIn("vim.cmd.source(vimrc)", init)

        lazy = (root / "lua" / "lazysetup.lua").read_text(encoding="utf-8")
        self.assertIn("folke/lazy.nvim", lazy)
        self.assertIn('{ import = "plugins" }', lazy)

        specs = sorted(path.name for path in (root / "lua" / "plugins").glob("*.lua"))
        self.assertEqual(specs, ["find.lua", "git.lua", "ui.lua"])
        for spec in specs:
            body = (root / "lua" / "plugins" / spec).read_text(encoding="utf-8")
            self.assertIn("return {", body, spec)


class HerdrAppConfigTests(unittest.TestCase):
    """Windows and Fedora deploy the single-file Herdr Desktop recipe next to the app."""

    def test_windows_and_fedora_deploy_herdr_app_recipe(self) -> None:
        for os_name in ("windows", "fedora"):
            data = manifest.Manifest(REPO_DIR, os_name)
            entries = {entry.name: entry for entry in data.configs()}
            self.assertIn("herdr-app", entries, os_name)
            self.assertEqual(entries["herdr-app"].source, "configs/herdr-app/RECIPE.md")
            self.assertEqual(entries["herdr-app"].targets, ["~/.config/herdr-app/RECIPE.md"])
            self.assertFalse(entries["herdr-app"].if_missing)

            ids = {cfg["id"] for cfg in catalog.build_catalog(data, manifest.Mirrors())["configs"]}
            self.assertIn("herdr-app", ids, os_name)

        debian_entries = {
            entry.name for entry in manifest.Manifest(REPO_DIR, "debian").configs()
        }
        self.assertNotIn("herdr-app", debian_entries)

    def test_herdr_app_recipe_references_mods_and_layout_steps(self) -> None:
        recipe = (REPO_DIR / "configs" / "herdr-app" / "RECIPE.md").read_text(encoding="utf-8")
        for token in (
            "munza/herdr-mods",
            "RolinShmily/herdr-sftp",
            "better-sidebar",
            "better-files",
            "better-changes",
            "better-icons",
            "mods/sftp",
            "panel-tabs",
            "switcher",
            "layout.clone",
            "layout.switch",
        ):
            self.assertIn(token, recipe)


class CatalogTests(unittest.TestCase):
    def test_all_profiles_build(self) -> None:
        mirrors = manifest.load_mirrors(REPO_DIR)
        for os_name in PROFILES:
            data = manifest.Manifest(REPO_DIR, os_name)
            built = catalog.build_catalog(data, mirrors)
            self.assertEqual(built["schema"], catalog.SCHEMA)
            app_ids = [app["id"] for app in built["apps"]]
            self.assertEqual(len(app_ids), len(set(app_ids)))
            config_ids = [entry["id"] for entry in built["configs"]]
            self.assertEqual(len(config_ids), len(set(config_ids)))
            for entry in data.configs():
                self.assertIn(entry.name, config_ids)
                if entry.source:
                    self.assertTrue(
                        (REPO_DIR / entry.source).exists(),
                        f"{os_name}: missing source {entry.source}",
                    )

    def test_font_apps(self) -> None:
        expected = {"font:MapleMono-NF-CN", "font:Inter", "font:SourceHanSansSC"}
        for os_name in ("debian", "fedora"):
            built = catalog.build_catalog(
                manifest.Manifest(REPO_DIR, os_name),
                manifest.load_mirrors(REPO_DIR),
            )
            ids = {app["id"] for app in built["apps"]}
            self.assertTrue(expected <= ids, f"{os_name}: {expected - ids}")

        windows = catalog.build_catalog(
            manifest.Manifest(REPO_DIR, "windows"),
            manifest.load_mirrors(REPO_DIR),
        )
        windows_ids = {app["id"] for app in windows["apps"]}
        windows_expected = {
            "font:Maple-Mono-NF-CN",
            "font:Inter",
            "font:SourceHanSansSC",
        }
        self.assertTrue(windows_expected <= windows_ids)

        termux = catalog.build_catalog(
            manifest.Manifest(REPO_DIR, "termux"),
            manifest.load_mirrors(REPO_DIR),
        )
        termux_ids = {app["id"] for app in termux["apps"]}
        self.assertIn("font:MapleMono-NF-CN", termux_ids)
        self.assertNotIn("font:Inter", termux_ids)

    def test_profiles_exclude_archived_manifests(self) -> None:
        available = manifest.profiles(REPO_DIR)
        self.assertEqual(available, ("debian", "fedora", "windows"))
        for retired in ("arch", "termux"):
            self.assertNotIn(retired, available)
            self.assertTrue(manifest.is_archived(REPO_DIR, retired))
            self.assertFalse((REPO_DIR / "manifest" / f"{retired}.json").exists())
            # Still loadable by explicit name for reference and audits.
            self.assertTrue(manifest.Manifest(REPO_DIR, retired).data)
        self.assertFalse(manifest.is_archived(REPO_DIR, "debian"))

    def test_mirror_fields(self) -> None:
        data = manifest.Manifest(REPO_DIR, "windows")
        built = catalog.build_catalog(data, manifest.load_mirrors(REPO_DIR))
        fields = {field["id"]: field for field in built["mirrors"]["fields"]}
        self.assertEqual(set(fields), {"github", "npm", "pypi", "go", "scoop"})
        self.assertEqual(fields["pypi"]["type"], "list")
        self.assertEqual(fields["scoop"]["type"], "list")
        self.assertNotIn("uv-install", fields)

    def test_default_and_cn_profiles(self) -> None:
        default = manifest.load_mirrors(REPO_DIR)
        self.assertEqual(default.profile, "global")
        self.assertEqual(default.pypi_indexes, [])

        cn = manifest.load_mirrors(REPO_DIR, "cn")
        self.assertEqual(cn.profile, "cn")
        self.assertTrue(any("tuna" in url for url in cn.pypi_indexes))
        self.assertTrue(any("ustc" in url for url in cn.pypi_indexes))
        self.assertTrue(cn.github_proxies)

    def test_missing_profile(self) -> None:
        with self.assertRaises(manifest.ManifestError):
            manifest.load_mirrors(REPO_DIR, "does-not-exist")

    def test_resolve(self) -> None:
        available = ["a", "b"]
        self.assertEqual(catalog.resolve(None, available), {"a", "b"})
        self.assertEqual(catalog.resolve("all", available), {"a", "b"})
        self.assertEqual(catalog.resolve("none", available), set())
        self.assertEqual(catalog.resolve("a", available), {"a"})
        with self.assertRaises(catalog.SelectionError):
            catalog.resolve("missing", available)


if __name__ == "__main__":
    unittest.main()
