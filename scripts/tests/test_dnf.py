"""Offline tests for dnf system package installation.

The installer must not replace anything that is already installed unless the
requested package genuinely cannot coexist with it, so the `--allowerasing`
retry is scoped: it only runs for packages that exist but failed to install,
never for a name no repository provides.
"""

from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS_DIR))

from lib import installers  # noqa: E402


def completed(
    command: list[str], returncode: int = 0, stdout: str = ""
) -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess(command, returncode, stdout, "")


def install_calls(calls: list[list[str]]) -> list[list[str]]:
    return [call for call in calls if call[0] == "dnf" and "install" in call]


class DnfInstallTests(unittest.TestCase):
    def test_conflicting_package_is_retried_with_allowerasing(self) -> None:
        calls: list[list[str]] = []

        def fake_run(command: list[str], **kwargs) -> subprocess.CompletedProcess:
            calls.append(command)
            if command[0] == "dnf" and command[1] == "repoquery":
                return completed(command, 0, f"{command[-1]}-1.0.x86_64\n")
            if command[0] == "dnf":
                return completed(command)
            # ffmpeg-free only lands once dnf may replace the conflicting package.
            allowed_erasing = any("--allowerasing" in call for call in calls)
            installed = command[-1] != "ffmpeg-free" or allowed_erasing
            return completed(command, 0 if installed else 1)

        with mock.patch.object(installers.sysinfo, "run", side_effect=fake_run), mock.patch.object(
            installers.sysinfo, "warn"
        ) as warn:
            installers.install_system_packages("fedora", "dnf", ["zsh", "ffmpeg-free"])

        self.assertEqual(
            install_calls(calls),
            [
                ["dnf", "install", "-y", "--skip-broken", "zsh", "ffmpeg-free"],
                ["dnf", "install", "-y", "--allowerasing", "ffmpeg-free"],
            ],
        )
        # One warning for the skipped package before the retry recovered it.
        warn.assert_called_once()
        self.assertIn("ffmpeg-free", warn.call_args.args[0])

    def test_package_still_missing_after_retry_warns_twice(self) -> None:
        calls: list[list[str]] = []

        def fake_run(command: list[str], **kwargs) -> subprocess.CompletedProcess:
            calls.append(command)
            if command[0] == "dnf" and command[1] == "repoquery":
                return completed(command, 0, f"{command[-1]}-1.0.x86_64\n")
            if command[0] == "dnf":
                return completed(command)
            return completed(command, 0 if command[-1] == "zsh" else 1)

        with mock.patch.object(installers.sysinfo, "run", side_effect=fake_run), mock.patch.object(
            installers.sysinfo, "warn"
        ) as warn:
            installers.install_system_packages("fedora", "dnf", ["zsh", "ffmpeg-free"])

        self.assertEqual(len(install_calls(calls)), 2)
        self.assertEqual(warn.call_count, 2)
        self.assertIn("ffmpeg-free", warn.call_args.args[0])

    def test_unknown_package_is_reported_and_not_forced(self) -> None:
        calls: list[list[str]] = []

        def fake_run(command: list[str], **kwargs) -> subprocess.CompletedProcess:
            calls.append(command)
            if command[0] == "dnf" and command[1] == "repoquery":
                # No repository provides a typo'd name.
                return completed(command, 1, "")
            if command[0] == "dnf":
                return completed(command)
            return completed(command, 0 if command[-1] == "zsh" else 1)

        with mock.patch.object(installers.sysinfo, "run", side_effect=fake_run), mock.patch.object(
            installers.sysinfo, "warn"
        ) as warn:
            installers.install_system_packages("fedora", "dnf", ["zsh", "no-such-package"])

        self.assertEqual(
            install_calls(calls), [["dnf", "install", "-y", "--skip-broken", "zsh", "no-such-package"]]
        )
        messages = " ".join(call.args[0] for call in warn.call_args_list)
        self.assertIn("no-such-package", messages)

    def test_warning_free_when_everything_landed(self) -> None:
        with mock.patch.object(
            installers.sysinfo, "run", side_effect=lambda command, **kwargs: completed(command)
        ), mock.patch.object(installers.sysinfo, "warn") as warn:
            installers.install_system_packages("fedora", "dnf", ["zsh", "git"])

        warn.assert_not_called()

    def test_failure_without_installed_packages_raises(self) -> None:
        with mock.patch.object(
            installers.sysinfo,
            "run",
            side_effect=lambda command, **kwargs: completed(command, 1),
        ), mock.patch.object(installers.sysinfo, "warn"):
            with self.assertRaises(installers.sysinfo.CommandError):
                installers.install_system_packages("fedora", "dnf", ["zsh", "git"])

    def test_allowerasing_retry_not_used_when_everything_landed(self) -> None:
        calls: list[list[str]] = []

        def fake_run(command: list[str], **kwargs) -> subprocess.CompletedProcess:
            calls.append(command)
            return completed(command)

        with mock.patch.object(installers.sysinfo, "run", side_effect=fake_run), mock.patch.object(
            installers.sysinfo, "warn"
        ) as warn:
            installers.install_system_packages(
                "fedora", "dnf", ["nodejs24-bin", "nodejs24-npm-bin"]
            )

        self.assertEqual(
            install_calls(calls),
            [
                [
                    "dnf",
                    "install",
                    "-y",
                    "--skip-broken",
                    "nodejs24-bin",
                    "nodejs24-npm-bin",
                ]
            ],
        )
        warn.assert_not_called()


if __name__ == "__main__":
    unittest.main()
