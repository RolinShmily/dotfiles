"""Offline tests for manifest-declared APT repositories (aptRepos).

Covers three layers: manifest validation (a malformed entry writes root-owned
files, so it must fail at load time), OpenPGP dearmoring (no gpg in the install
path), and the installer's command sequence.
"""

from __future__ import annotations

import base64
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from unittest import mock

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
REPO_DIR = SCRIPTS_DIR.parent
sys.path.insert(0, str(SCRIPTS_DIR))

from lib import installers, manifest  # noqa: E402

ARMORED_KEY = b"""-----BEGIN PGP PUBLIC KEY BLOCK-----

Version: test

mQENBAAA
=abcd
-----END PGP PUBLIC KEY BLOCK-----
"""
# b64decode("mQENBAAA") -> 0x99 0x01 0x0d 0x04 0x00 0x00: old-format public key packet.
BINARY_KEY = base64.b64decode("mQENBAAA")


def completed(command: list[str], returncode: int = 0, stdout: str = "") -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess(command, returncode, stdout, "")


def write_manifest(root: Path, data: dict) -> Path:
    directory = root / "manifest"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "debian.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


class ManifestValidationTests(unittest.TestCase):
    def load(self, entry: dict) -> list[manifest.AptRepoEntry]:
        with tempfile.TemporaryDirectory() as tmp:
            write_manifest(Path(tmp), {"packageManager": "apt", "aptRepos": [entry]})
            return manifest.Manifest(Path(tmp), "debian").apt_repos()

    def assert_invalid(self, entry: dict, fragment: str) -> None:
        with redirect_stderr(StringIO()), self.assertRaises(manifest.ManifestError) as caught:
            self.load(entry)
        self.assertIn(fragment, str(caught.exception))

    def test_minimal_entry_round_trips(self) -> None:
        entries = self.load({"name": "example", "sources": ["Types: deb"], "provides": ["zzz"]})
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].name, "example")
        self.assertEqual(entries[0].sources, ["Types: deb"])
        self.assertEqual(entries[0].provides, ["zzz"])
        self.assertEqual(entries[0].removes, [])

    def test_missing_provides_rejected(self) -> None:
        self.assert_invalid({"name": "example", "sources": ["Types: deb"]}, "provides is empty")

    def test_absent_key_returns_empty_list(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            write_manifest(Path(tmp), {"packageManager": "apt"})
            self.assertEqual(manifest.Manifest(Path(tmp), "debian").apt_repos(), [])

    def test_name_cannot_escape_sources_dir(self) -> None:
        self.assert_invalid({"name": "../evil", "sources": ["Types: deb"]}, "must match")

    def test_empty_sources_rejected(self) -> None:
        self.assert_invalid({"name": "example", "sources": []}, "sources is empty")

    def test_key_url_and_path_must_pair(self) -> None:
        self.assert_invalid(
            {"name": "example", "keyUrl": "https://example.test/key", "sources": ["Types: deb"]},
            "must be set together",
        )

    def test_key_path_must_be_a_keyring(self) -> None:
        self.assert_invalid(
            {
                "name": "example",
                "keyUrl": "https://example.test/key",
                "keyPath": "/etc/passwd",
                "sources": ["Types: deb"],
            },
            "keyPath must live under",
        )

    def test_invalid_package_in_removes_rejected(self) -> None:
        self.assert_invalid(
            {"name": "example", "sources": ["Types: deb"], "removes": ["../npm"]},
            "invalid package name",
        )


class OpenPgpKeyTests(unittest.TestCase):
    def test_armored_key_is_dearmored(self) -> None:
        self.assertEqual(installers._pgp_key_bytes(ARMORED_KEY), BINARY_KEY)

    def test_binary_key_passes_through(self) -> None:
        self.assertEqual(installers._pgp_key_bytes(BINARY_KEY), BINARY_KEY)

    def test_html_error_page_rejected(self) -> None:
        self.assertIsNone(installers._pgp_key_bytes(b"<!DOCTYPE html><html></html>"))

    def test_unterminated_armor_rejected(self) -> None:
        self.assertIsNone(
            installers._pgp_key_bytes(b"-----BEGIN PGP PUBLIC KEY BLOCK-----\n\nmQENBAAA\n")
        )


class EnableAptRepoTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.entry = manifest.AptRepoEntry(
            name="nodesource",
            key_url="https://example.test/key",
            key_path=str(self.root / "keyrings" / "nodesource.gpg"),
            sources=["Types: deb", "URIs: https://example.test/node_24.x"],
            provides=["nodejs"],
            removes=["npm"],
        )
        self.calls: list[list[str]] = []

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def fake_run(self, command: list[str], **kwargs) -> subprocess.CompletedProcess:
        self.calls.append(command)
        if command[0] == "dpkg-query":
            return completed(command, 0 if command[-1] == "npm" else 1, "install ok installed\n")
        if command[0] == "install":
            # Stand in for coreutils install(1): copy staged -> destination.
            destination = Path(command[-1])
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(command[-2], destination)
        return completed(command)

    def fake_download(self, url, dest: Path, mirrors, **kwargs) -> None:
        Path(dest).write_bytes(ARMORED_KEY)

    def run_enable(self, package_manager: str = "apt") -> None:
        sources_dir = self.root / "sources.list.d"
        sources_dir.mkdir(parents=True, exist_ok=True)
        with mock.patch.object(installers, "APT_SOURCES_DIR", sources_dir), mock.patch.object(
            installers.net, "download", side_effect=self.fake_download
        ), mock.patch.object(installers.sysinfo, "run", side_effect=self.fake_run), mock.patch.object(
            installers.sysinfo, "info"
        ), mock.patch.object(installers.sysinfo, "success"):
            installers.enable_apt_repo(package_manager, self.entry, manifest.Mirrors())

    def test_non_apt_package_manager_is_skipped(self) -> None:
        self.run_enable("dnf")
        self.assertEqual(self.calls, [])
        self.assertFalse(Path(self.entry.key_path).exists())

    def test_writes_binary_keyring_then_sources(self) -> None:
        self.run_enable()

        self.assertEqual(Path(self.entry.key_path).read_bytes(), BINARY_KEY)
        sources = self.root / "sources.list.d" / "nodesource.sources"
        self.assertEqual(
            sources.read_text(encoding="utf-8"),
            "Types: deb\nURIs: https://example.test/node_24.x\n",
        )
        installs = [call for call in self.calls if call[0] == "install"]
        self.assertEqual([call[-1] for call in installs], [self.entry.key_path, str(sources)])
        self.assertEqual(installs[0][1:4], ["-D", "-m", "0644"])

    def test_removes_only_installed_collisions(self) -> None:
        self.run_enable()
        removes = [call for call in self.calls if call[0] == "apt-get"]
        self.assertEqual(removes, [["apt-get", "remove", "-y", "npm"]])

    def test_configured_repository_is_left_alone(self) -> None:
        self.run_enable()
        self.calls.clear()
        self.run_enable()
        self.assertEqual(self.calls, [])

    def test_dry_run_still_prints_target_paths(self) -> None:
        with mock.patch.object(installers.sysinfo, "DRY_RUN", True):
            self.run_enable()
        installs = [call for call in self.calls if call[0] == "install"]
        self.assertEqual(len(installs), 2)
        self.assertEqual(installs[0][-1], self.entry.key_path)
        # Dry runs cannot probe dpkg, so every declared removal is planned.
        self.assertEqual(
            [call for call in self.calls if call[0] == "apt-get"],
            [["apt-get", "remove", "-y", "npm"]],
        )

    def test_unusable_key_aborts_before_writing_sources(self) -> None:
        def html_download(url, dest: Path, mirrors, **kwargs) -> None:
            Path(dest).write_bytes(b"<html>blocked</html>")

        sources_dir = self.root / "sources.list.d"
        sources_dir.mkdir(parents=True, exist_ok=True)
        with mock.patch.object(installers, "APT_SOURCES_DIR", sources_dir), mock.patch.object(
            installers.net, "download", side_effect=html_download
        ), mock.patch.object(installers.sysinfo, "run", side_effect=self.fake_run):
            with self.assertRaises(installers.sysinfo.CommandError):
                installers.enable_apt_repo("apt", self.entry, manifest.Mirrors())
        self.assertEqual([call for call in self.calls if call[0] == "install"], [])


class ApplicableRepoScopeTests(unittest.TestCase):
    """Invariant: a repository never touches a host that does not need it."""

    def setUp(self) -> None:
        self.repo = manifest.AptRepoEntry(name="nodesource", provides=["nodejs"], removes=["npm"])

    def test_repository_applies_when_its_package_is_requested(self) -> None:
        self.assertEqual(
            installers.applicable_apt_repos([self.repo], ["zsh", "nodejs"]), [self.repo]
        )

    def test_repository_is_skipped_for_unrelated_packages(self) -> None:
        # Installing only zsh must not add the archive or remove npm.
        self.assertEqual(installers.applicable_apt_repos([self.repo], ["zsh"]), [])

    def test_repository_is_skipped_without_packages(self) -> None:
        self.assertEqual(installers.applicable_apt_repos([self.repo], []), [])


class NodeVersionTests(unittest.TestCase):
    """Regression guard for the Debian 13 Node 20 / missing npm package bug."""

    def test_debian_installs_node_from_the_declared_repository(self) -> None:
        data = manifest.Manifest(REPO_DIR, "debian")
        packages = data.array("packages")
        self.assertIn("nodejs", packages)
        # NodeSource's nodejs bundles npm; Debian's separate npm collides with it.
        self.assertNotIn("npm", packages)
        repos = data.apt_repos()
        self.assertEqual([repo.name for repo in repos], ["nodesource"])
        # Declaring which packages the archive is for keeps it (and its npm
        # removal) away from hosts that are not installing nodejs.
        self.assertEqual(repos[0].provides, ["nodejs"])
        self.assertIn("npm", repos[0].removes)
        self.assertTrue(
            any("node_24.x" in line for line in repos[0].sources), repos[0].sources
        )

    def test_fedora_pins_a_versioned_node_and_drops_the_missing_npm_package(self) -> None:
        data = manifest.Manifest(REPO_DIR, "fedora")
        packages = data.array("packages")
        # Fedora 45 has no `npm` package name at all; npm ships with nodejs24-npm.
        self.assertNotIn("npm", packages)
        self.assertNotIn("nodejs", packages)
        # `-bin` carries the /usr/bin/node alternative and `-npm-bin` the
        # /usr/bin/npm one; the meta package alone would leave a host that still
        # has Fedora's `nodejs`/`nodejs-npm` selectors on the old stream.
        self.assertIn("nodejs24-bin", packages)
        self.assertIn("nodejs24-npm", packages)
        self.assertIn("nodejs24-npm-bin", packages)
        self.assertEqual(data.apt_repos(), [])

    def test_nodejs_is_listed_before_npm(self) -> None:
        packages = manifest.Manifest(REPO_DIR, "fedora").array("packages")
        self.assertLess(packages.index("nodejs24-bin"), packages.index("nodejs24-npm"))
        self.assertLess(packages.index("nodejs24-npm"), packages.index("nodejs24-npm-bin"))


if __name__ == "__main__":
    unittest.main()
