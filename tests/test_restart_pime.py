#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Regression tests for the two PIME launcher protocols and process layouts."""

import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import restart_pime as restart


class LauncherTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.install = Path(self.temporary.name).resolve()
        self.launcher = self.install / "PIMELauncher.exe"
        self.launcher.touch()
        self.api = mock.Mock()

    def process(self, pid, parent_pid, relative_path="PIMELauncher.exe"):
        path = self.install / relative_path
        return {"pid": pid, "parent_pid": parent_pid, "name": path.name, "path": str(path)}

    def test_beta_restart_uses_worker_for_pipe_and_backend(self):
        (self.install / "version.txt").write_text("2.0.0-beta4", encoding="utf-8")
        old_watchdog, old_worker = self.process(10, 1), self.process(11, 10)
        new_watchdog, new_worker = self.process(20, 1), self.process(21, 20)
        python = "python/python3/python.exe"
        old_backend = self.process(12, 11, python)
        new_backend = self.process(22, 21, python)
        settings = self.process(23, 1, python)
        self.api.processes.return_value = [old_worker, old_backend, old_watchdog, settings]

        def restart_launcher(api, install, line_based):
            self.assertIs(api, self.api)
            self.assertEqual(install, self.install.resolve())
            self.assertTrue(line_based)
            api.processes.return_value = [new_watchdog, new_worker, new_backend, settings]
            return new_watchdog, new_worker

        with mock.patch.object(restart, "WindowsAPI", return_value=self.api), \
                mock.patch.object(restart, "graceful_launcher_restart", side_effect=restart_launcher), \
                mock.patch.object(restart, "run_bounded_probe", return_value={"table_ready": True}) as probe:
            result = restart.restart_and_verify(self.install, 93889)
        probe.assert_called_once_with(self.install.resolve(), 93889, 21)
        self.assertEqual(result["launcher_before"], old_watchdog)
        self.assertEqual(result["pipe_host_after"], new_worker)
        self.assertEqual(result["backends_before"], [old_backend])
        self.assertEqual(result["backends_after"], [new_backend])
        self.api.launcher_window.assert_not_called()

    def test_beta_waits_for_worker_and_rejects_independent_launchers(self):
        watchdog = self.process(10, 1)
        self.api.processes.return_value = [watchdog]
        self.assertEqual(restart.launcher_tree(self.api, self.install, True), (watchdog, None))
        self.api.processes.return_value.append(self.process(11, 2))
        with self.assertRaisesRegex(RuntimeError, "independent"):
            restart.launcher_tree(self.api, self.install, True)


class ProtocolTests(unittest.TestCase):
    def probe(self, responses, line_based=True):
        replies = [json.dumps({"success": True, "seqNum": i, **reply}).encode("utf-8")
                   for i, reply in enumerate(responses, 1)]
        reader = io.BytesIO(b"".join(reply + b"\n" for reply in replies))
        self.messages = []

        def write(fd, data):
            self.assertEqual(data.endswith(b"\n"), line_based)
            self.messages.append(json.loads(data))
            return len(data)

        with mock.patch.object(restart.os, "fdopen", return_value=reader), \
                mock.patch.object(restart.os, "write", side_effect=write), \
                mock.patch.object(restart.os, "read", side_effect=replies), \
                mock.patch.object(restart.time, "sleep"):
            restart.probe_requests(42, line_based)

    def test_beta_waits_for_initial_load_and_reload_after_activation(self):
        loading, ready = {"return": True}, {"return": False}
        self.probe([{}, loading, ready, {}, loading, ready, {}])
        self.assertEqual([m["method"] for m in self.messages], [
            "init", "filterKeyDown", "filterKeyDown", "onActivate",
            "filterKeyDown", "filterKeyDown", "onDeactivate",
        ])
        for message in self.messages:
            if message["method"] == "filterKeyDown":
                self.assertEqual(message["keyCode"], 0x12)
                self.assertEqual(message["keyStates"][0x12], 0x80)

    def test_beta_loading_timeout_does_not_activate(self):
        with mock.patch.object(restart.time, "monotonic", side_effect=[0, 4]), \
                self.assertRaisesRegex(RuntimeError, "did not finish loading"):
            self.probe([{}, {"return": True}])
        self.assertEqual([m["method"] for m in self.messages], ["init", "filterKeyDown"])

    def test_beta_rejects_failed_request_after_activation(self):
        with self.assertRaisesRegex(RuntimeError, "request failed: filterKeyDown"):
            self.probe([{}, {"return": False}, {}, {"success": False}])
        self.assertEqual([m["method"] for m in self.messages],
                         ["init", "filterKeyDown", "onActivate", "filterKeyDown"])

    def test_legacy_protocol_activates_without_key_probes_or_newlines(self):
        self.probe([{}, {}, {}], line_based=False)
        self.assertEqual([m["method"] for m in self.messages],
                         ["init", "onActivate", "onDeactivate"])
