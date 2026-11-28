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
    def test_beta_sends_json_lines_and_waits_until_the_table_is_ready(self):
        responses = [{"success": True, "seqNum": i} for i in range(1, 6)]
        responses[2]["return"] = True
        responses[3]["return"] = False
        reader = io.BytesIO(b"".join(json.dumps(reply).encode("utf-8") + b"\n" for reply in responses))
        with mock.patch.object(restart.os, "fdopen", return_value=reader), \
                mock.patch.object(restart.os, "write", side_effect=lambda fd, data: len(data)) as write, \
                mock.patch.object(restart.time, "sleep"):
            restart.probe_requests(42, True)
        messages = [call.args[1] for call in write.call_args_list]
        self.assertTrue(all(message.endswith(b"\n") for message in messages))
        self.assertEqual([json.loads(message)["method"] for message in messages],
                         ["init", "onActivate", "filterKeyDown", "filterKeyDown", "onDeactivate"])
