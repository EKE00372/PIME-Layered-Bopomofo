#!/usr/bin/env python3
# Behavior specified by the user. Tests generated with Codex (GPT-6.1) assistance.
# SPDX-License-Identifier: MIT
"""Temporary-file tests; never modify installed PIME or start processes."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
spec = importlib.util.spec_from_file_location("apply_bpmf_under_test", str(ROOT / "apply_bpmf.py"))
tool = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = tool
spec.loader.exec_module(tool)


def payload(chars):
    return json.dumps({
        "ename": "UnitTest", "cname": "Unit test", "selkey": "123456789",
        "keynames": {"u": "\u3127", "4": "\u02cb"},
        "cincount": {"cjk": len(chars), "totalchardefs": len(chars)},
        "chardefs": {"u4": chars}, "dupchardefs": {}, "privateuse": {}
    }, ensure_ascii=False).encode("utf-8")


class ApplyTransactionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="pime-apply-unit-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.source = self.root / "source.json"
        self.target = self.root / "installed" / "bpmf.json"
        self.target.parent.mkdir()
        self.backups = self.root / "backups"
        self.old, self.new = payload(["\u820a"]), payload(["\u65b0", "\u5b57"])
        self.source.write_bytes(self.new)
        self.target.write_bytes(self.old)

    def prepare(self):
        return tool.prepare_operation(self.source, self.target, self.backups)

    def fake_replace(self, target, incoming, native_backup):
        self.assertEqual(Path(target), self.target)
        self.assertEqual(Path(incoming).parent, self.target.parent)
        self.assertEqual(Path(native_backup).parent, self.target.parent)
        shutil.copy2(str(target), str(native_backup))
        os.replace(str(incoming), str(target))

    def state(self, path):
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))

    def test_invalid_source_creates_no_backup(self):
        self.source.write_bytes(b"{invalid JSON")
        with self.assertRaises(tool.ApplyError):
            self.prepare()
        self.assertFalse(self.backups.exists())
        self.assertEqual(self.target.read_bytes(), self.old)

    def test_empty_table_is_rejected(self):
        empty = json.loads(self.new.decode("utf-8"))
        empty["chardefs"], empty["cincount"] = {}, {"totalchardefs": 0}
        with self.assertRaises(tool.ApplyError):
            tool.validate_table_bytes(json.dumps(empty).encode("utf-8"))

    def test_prepare_backup_is_exact_and_records_hashes(self):
        record_path, record = self.prepare()
        self.assertTrue(Path(record_path).is_file())
        self.assertEqual(Path(record["backup"]).read_bytes(), self.old)
        self.assertEqual(record["source_sha256"].lower(), hashlib.sha256(self.new).hexdigest())
        self.assertEqual(record["target_sha256_before"].lower(), hashlib.sha256(self.old).hexdigest())
        self.assertEqual(self.target.read_bytes(), self.old)

    def test_repeated_backups_are_unique(self):
        path1, first = self.prepare()
        path2, second = self.prepare()
        self.assertNotEqual(Path(path1), Path(path2))
        self.assertNotEqual(Path(first["backup"]), Path(second["backup"]))
        for record in (first, second):
            self.assertEqual(Path(record["backup"]).read_bytes(), self.old)

    def test_success_replaces_after_verified_backup(self):
        record_path, record = self.prepare()
        result = tool.apply_operation(record_path, self.target, replace_callback=self.fake_replace)
        self.assertEqual(result["status"], "applied")
        self.assertEqual(self.state(record_path)["status"], "applied")
        self.assertEqual(self.target.read_bytes(), self.new)
        self.assertEqual(Path(record["backup"]).read_bytes(), self.old)

    def test_changed_target_is_not_overwritten(self):
        record_path, record = self.prepare()
        changed = payload(["\u4ed6"])
        self.target.write_bytes(changed)
        replace = mock.Mock(side_effect=AssertionError("must not replace"))
        with self.assertRaises(tool.ApplyError):
            tool.apply_operation(record_path, self.target, replace_callback=replace)
        replace.assert_not_called()
        self.assertEqual(self.target.read_bytes(), changed)
        self.assertEqual(Path(record["backup"]).read_bytes(), self.old)

    def test_changed_source_is_not_applied(self):
        record_path, record = self.prepare()
        self.source.write_bytes(payload(["\u6539"]))
        replace = mock.Mock(side_effect=AssertionError("must not replace"))
        with self.assertRaises(tool.ApplyError):
            tool.apply_operation(record_path, self.target, replace_callback=replace)
        replace.assert_not_called()
        self.assertEqual(self.target.read_bytes(), self.old)
        self.assertEqual(Path(record["backup"]).read_bytes(), self.old)

    def test_corrupt_backup_prevents_replacement(self):
        record_path, record = self.prepare()
        Path(record["backup"]).write_bytes(b"damaged backup")
        replace = mock.Mock(side_effect=AssertionError("must not replace"))
        with self.assertRaises(tool.ApplyError):
            tool.apply_operation(record_path, self.target, replace_callback=replace)
        replace.assert_not_called()
        self.assertEqual(self.target.read_bytes(), self.old)

    def test_replace_failure_preserves_original(self):
        record_path, record = self.prepare()
        replace = mock.Mock(side_effect=OSError("simulated replacement failure"))
        try:
            tool.apply_operation(record_path, self.target, replace_callback=replace)
        except (tool.ApplyError, OSError):
            pass
        self.assertNotEqual(self.state(record_path)["status"], "applied")
        self.assertEqual(self.target.read_bytes(), self.old)
        self.assertEqual(Path(record["backup"]).read_bytes(), self.old)

    def test_partial_native_failure_is_not_hidden(self):
        record_path, record = self.prepare()
        def fail(target, incoming, native_backup):
            os.replace(str(target), str(native_backup))
            raise OSError(1177, "simulated partial native replacement failure")
        try:
            tool.apply_operation(record_path, self.target, replace_callback=fail)
        except (tool.ApplyError, OSError):
            pass
        state = self.state(record_path)
        self.assertNotEqual(state["status"], "applied")
        self.assertEqual(Path(record["backup"]).read_bytes(), self.old)
        if self.target.exists():
            self.assertEqual(self.target.read_bytes(), self.old)
        else:
            self.assertEqual(state["status"], "restore_required")

    def test_identical_source_still_has_pre_apply_backup(self):
        self.target.write_bytes(self.new)
        record_path, record = self.prepare()
        self.assertEqual(Path(record["backup"]).read_bytes(), self.new)
        result = tool.apply_operation(record_path, self.target, replace_callback=self.fake_replace)
        self.assertEqual(result["status"], "applied")
        self.assertEqual(self.target.read_bytes(), self.new)
        self.assertEqual(Path(record["backup"]).read_bytes(), self.new)


if __name__ == "__main__":
    unittest.main(verbosity=2)
