"""Offline tests for Scoop availability and graceful skips."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS_DIR))

from lib import installers, platform_info  # noqa: E402


class ScoopAvailableTests(unittest.TestCase):
    def test_adds_shims_directory_to_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shims = root / "shims"
            shims.mkdir()
            with mock.patch.object(platform_info, "scoop_root", return_value=root), \
                 mock.patch.object(platform_info, "which", side_effect=[None, "scoop"]), \
                 mock.patch.dict(os.environ, {"PATH": ""}, clear=False):
                self.assertTrue(installers.scoop_available())
                self.assertEqual(os.environ["PATH"], str(shims))

    def test_missing_scoop_stays_unavailable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(platform_info, "scoop_root", return_value=Path(tmp)), \
                 mock.patch.object(platform_info, "which", return_value=None):
                self.assertFalse(installers.scoop_available())


class Aria2ConfigTests(unittest.TestCase):
    """aria2 runs with --no-conf, so its async-DNS fix must live in Scoop's options."""

    def _run(self, existing: str):
        manifest = mock.Mock()
        manifest.array.return_value = ["aria2"]

        def fake_run(command, **kwargs):
            if kwargs.get("capture"):
                return mock.Mock(stdout=existing)
            return mock.Mock(stdout="")

        with mock.patch.object(installers, "scoop_available", return_value=True), \
             mock.patch.object(installers.sysinfo, "run", side_effect=fake_run) as run_cmd, \
             mock.patch.dict(os.environ, {"PATH": ""}, clear=False):
            installers.configure_aria2(manifest)
        return [call.args[0] for call in run_cmd.call_args_list]

    def test_merges_async_dns_into_existing_options(self) -> None:
        commands = self._run("--check-certificate=false\n")
        self.assertIn(
            ["scoop", "config", "aria2-options", "--check-certificate=false --async-dns=false"],
            commands,
        )

    def test_adds_async_dns_when_no_options_are_set(self) -> None:
        commands = self._run("")
        self.assertIn(["scoop", "config", "aria2-options", "--async-dns=false"], commands)

    def test_keeps_existing_async_dns_flag(self) -> None:
        commands = self._run("--async-dns=false")
        rewrites = [
            command
            for command in commands
            if command[:3] == ["scoop", "config", "aria2-options"] and len(command) > 3
        ]
        self.assertEqual(rewrites, [])


class ScoopSkipTests(unittest.TestCase):
    def test_scoop_install_skips_without_scoop(self) -> None:
        with mock.patch.object(platform_info, "which", return_value=None), \
             mock.patch.object(platform_info, "scoop_root", return_value=Path("/nonexistent-srp")), \
             mock.patch.object(platform_info, "warn") as warn, \
             mock.patch.object(platform_info, "run") as run:
            installers.scoop_install("vim")
        warn.assert_called_once()
        run.assert_not_called()

    def test_buckets_skip_without_scoop(self) -> None:
        mirrors = mock.Mock(scoop_buckets=["extras = https://example.com/extras"])
        with mock.patch.object(platform_info, "which", return_value=None), \
             mock.patch.object(platform_info, "scoop_root", return_value=Path("/nonexistent-srp")), \
             mock.patch.object(platform_info, "warn") as warn, \
             mock.patch.object(platform_info, "run") as run:
            installers.configure_scoop_buckets(mirrors)
        warn.assert_called_once()
        run.assert_not_called()

    def test_aria2_skips_without_scoop(self) -> None:
        manifest = mock.Mock()
        manifest.array.return_value = ["aria2"]
        with mock.patch.object(platform_info, "which", return_value=None), \
             mock.patch.object(platform_info, "scoop_root", return_value=Path("/nonexistent-srp")), \
             mock.patch.object(platform_info, "warn") as warn, \
             mock.patch.object(platform_info, "run") as run:
            installers.configure_aria2(manifest)
        warn.assert_called_once()
        run.assert_not_called()

    def test_uv_python_skips_when_uv_missing(self) -> None:
        with mock.patch.object(platform_info, "which", return_value=None), \
             mock.patch.object(platform_info, "warn") as warn, \
             mock.patch.object(platform_info, "run") as run:
            installers.install_uv_python()
        warn.assert_called_once()
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
