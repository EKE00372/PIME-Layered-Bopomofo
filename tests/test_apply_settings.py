# SPDX-License-Identifier: MIT
"""Exercise the apply command in a temporary PIME installation and user profile."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import apply_bpmf as tool

REQUIRED = {"selCinType": 2, "sortByPhrase": False, "showPhrase": False}


@unittest.skipUnless(os.name == "nt", "Windows apply command")
class ApplySettingsTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.install = self.root / "PIME"
        self.table = self.install / tool.TABLE_RELATIVE
        self.table.parent.mkdir(parents=True)
        (self.install / "PIMELauncher.exe").touch()
        self.source = self.root / "bpmf-541.json"
        self.source.write_bytes((ROOT / self.source.name).read_bytes())
        self.old_table = b" " + self.source.read_bytes()
        self.table.write_bytes(self.old_table)
        self.defaults = self.install / "python/input_methods/chephonetic/config/config.json"
        self.defaults.parent.mkdir(parents=True)
        self.factory = {"selCinType": 0, "sortByPhrase": True, "showPhrase": True, "candPerPage": 9}
        self.defaults.write_text(json.dumps(self.factory), encoding="ascii")
        profile = self.root / "user"
        appdata = profile / "AppData/Roaming"
        self.config = appdata / "PIME/chephonetic/config.json"
        stack.enter_context(mock.patch.dict(os.environ, APPDATA=str(appdata), USERPROFILE=str(profile)))
        stack.enter_context(mock.patch.object(tool, "ROOT", self.root))
        self.replace = stack.enter_context(mock.patch.object(tool, "native_replace", side_effect=self.swap))
        self.restart = stack.enter_context(mock.patch.object(tool, "restart_and_verify", return_value={}))
        self.elevate = stack.enter_context(mock.patch.object(
            tool, "elevate_worker", side_effect=tool.ApplyError("UAC cancelled")
        ))

    def swap(self, target, incoming, backup):
        self.assertEqual(target, self.table)
        target.replace(backup)
        incoming.replace(target)

    def apply(self, *extra):
        with mock.patch("builtins.print"):
            return tool.main(["--install-dir", str(self.install), *extra])

    def backup_dir(self):
        operation, = (self.root / "backups").iterdir()
        return operation

    def test_menu_enter_and_one_select_541(self):
        for choice in ("", "1"):
            with self.subTest(choice=choice), mock.patch("builtins.input", return_value=choice):
                with mock.patch.object(tool, "validate_table_bytes", wraps=tool.validate_table_bytes) as validate:
                    self.assertEqual(self.apply("--menu", "--dry-run"), 0)
                    validate.assert_called_once_with(self.source.read_bytes(), for_install=True)
        self.assertFalse((self.root / "backups").exists())
        self.restart.assert_not_called()

    def test_menu_retries_then_installs_mcbopomofo_with_backup(self):
        other = self.root / "bpmf-mcbopomofo.json"
        other.write_bytes((ROOT / other.name).read_bytes())
        with mock.patch("builtins.input", side_effect=["x", "2"]) as prompt:
            self.assertEqual(self.apply("--menu"), 0)
        self.assertEqual(prompt.call_count, 2)
        self.assertEqual(self.table.read_bytes(), other.read_bytes())
        self.assertEqual((self.backup_dir() / "bpmf.before.json").read_bytes(), self.old_table)
        record = json.loads((self.backup_dir() / "apply-record.json").read_bytes())
        self.assertEqual(Path(record["source"]), other)
        self.restart.assert_called_once()

    def test_cancel_or_closed_input_leaves_installation_untouched(self):
        for choice in ("0", EOFError(), KeyboardInterrupt()):
            with self.subTest(choice=choice), mock.patch("builtins.input", side_effect=[choice]):
                with mock.patch.object(tool, "detect_install") as detect:
                    self.assertEqual(self.apply("--menu"), 0)
                    detect.assert_not_called()
        self.assertFalse((self.root / "backups").exists())
        self.assertFalse(self.config.exists())
        self.assertEqual(self.table.read_bytes(), self.old_table)
        self.elevate.assert_not_called()
        self.restart.assert_not_called()

    def test_menu_cannot_override_explicit_source(self):
        with mock.patch("sys.stderr"), self.assertRaises(SystemExit) as error:
            self.apply("--menu", "--source", str(self.source))
        self.assertEqual(error.exception.code, 2)
        self.assertFalse((self.root / "backups").exists())

    def test_first_use_preserves_shipped_defaults(self):
        self.assertEqual(self.apply(), 0)
        self.assertEqual(json.loads(self.config.read_bytes()), dict(self.factory, **REQUIRED))
        self.assertEqual(json.loads(self.defaults.read_bytes()), self.factory)
        self.assertFalse((self.backup_dir() / "config.before.json").exists())

    def test_existing_settings_are_backed_up_and_changed_before_restart(self):
        personal = dict(self.factory, selCinType=1, candPerPage=6, custom={"名稱": "保留"})
        original = json.dumps(personal, ensure_ascii=False).encode("utf-8")
        self.config.parent.mkdir(parents=True)
        self.config.write_bytes(original)

        def check_settings(*args):
            backup = self.backup_dir()
            self.assertEqual((backup / "config.before.json").read_bytes(), original)
            self.assertEqual((backup / "bpmf.before.json").read_bytes(), self.old_table)
            settings = json.loads(self.config.read_text(encoding="ascii"))
            self.assertEqual(settings, dict(personal, **REQUIRED))
            return {}

        self.restart.side_effect = check_settings
        self.assertEqual(self.apply(), 0)
        self.restart.assert_called_once()

    def test_matching_settings_are_not_rewritten(self):
        self.config.parent.mkdir(parents=True)
        original = json.dumps(REQUIRED, indent=7).encode("ascii")
        self.config.write_bytes(original)
        self.assertEqual(self.apply(), 0)
        self.assertEqual(self.config.read_bytes(), original)

    def test_legacy_settings_remain_available_for_pime_migration(self):
        legacy = self.root / "user/PIME/chephonetic/config.json"
        legacy.parent.mkdir(parents=True)
        original = json.dumps(dict(self.factory, keyboardLayout=2)).encode("ascii")
        legacy.write_bytes(original)

        def migrate(*args):
            self.assertFalse(self.config.exists())
            self.config.parent.mkdir(parents=True)
            self.config.write_bytes(legacy.read_bytes())
            return {}

        self.restart.side_effect = migrate
        self.assertEqual(self.apply(), 0)
        self.assertEqual(json.loads(self.config.read_bytes()), dict(json.loads(original), **REQUIRED))
        self.assertEqual((self.backup_dir() / "config.before.json").read_bytes(), original)

    def test_concurrent_setting_change_is_not_overwritten(self):
        self.config.parent.mkdir(parents=True)
        self.config.write_bytes(self.defaults.read_bytes())
        changed = json.dumps(dict(self.factory, fontSize=24)).encode("ascii")

        def change_settings(*args):
            self.swap(*args)
            self.config.write_bytes(changed)

        self.replace.side_effect = change_settings
        with self.assertRaises(tool.ApplyError):
            self.apply()
        self.assertEqual(self.config.read_bytes(), changed)
        self.restart.assert_not_called()
        record = json.loads((self.backup_dir() / "apply-record.json").read_bytes())
        self.assertEqual(record["status"], "applied_settings_failed")

    def test_dry_run_creates_no_files(self):
        self.assertEqual(self.apply("--dry-run"), 0)
        self.assertFalse(self.config.parent.exists())
        self.assertFalse((self.root / "backups").exists())
        self.replace.assert_not_called()
        self.restart.assert_not_called()

    def test_missing_table_and_bom_source_after_restart(self):
        self.table.unlink()
        expected = self.source.read_bytes()
        self.source.write_bytes(b"\xef\xbb\xbf" + expected)
        self.config.parent.mkdir(parents=True)
        self.config.write_bytes(self.defaults.read_bytes())
        self.assertEqual(self.apply("--dry-run"), 0)
        self.assertFalse(self.table.exists())
        self.assertFalse((self.root / "backups").exists())
        self.assertEqual(self.apply(), 0)
        self.assertEqual(self.table.read_bytes(), expected)
        self.assertEqual((self.backup_dir() / "config.before.json").read_bytes(), self.defaults.read_bytes())
        record = json.loads((self.backup_dir() / "apply-record.json").read_bytes())
        self.assertEqual(record["status"], "completed")
        self.assertIsNone(record["backup"])
        self.assertNotEqual(record["source_sha256"], record["installed_sha256"])
        self.replace.assert_not_called()
        self.restart.assert_called_once()

    def test_worker_reads_operation_record_once(self):
        record, _ = tool.prepare_operation(self.source, self.table, self.root / "backups")
        with mock.patch.object(Path, "read_text", autospec=True, side_effect=Path.read_text) as read:
            self.assertEqual(self.apply("--worker", str(record)), 0)
        self.assertEqual(sum(call.args[0] == record for call in read.call_args_list), 1)
        self.assertEqual(self.table.read_bytes(), self.source.read_bytes())
        self.restart.assert_not_called()

    def test_worker_can_create_missing_table_but_only_at_install_path(self):
        self.table.unlink()
        other = self.root / "wrong.json"
        wrong, _ = tool.prepare_operation(self.source, other, self.root / "backups")
        with self.assertRaisesRegex(tool.ApplyError, "目標"):
            self.apply("--worker", str(wrong))
        self.assertFalse(other.exists())
        self.assertFalse(self.table.exists())
        correct, _ = tool.prepare_operation(self.source, self.table, self.root / "backups")
        self.assertEqual(self.apply("--worker", str(correct)), 0)
        self.assertEqual(self.table.read_bytes(), self.source.read_bytes())
        self.assertFalse(self.config.exists())
        self.restart.assert_not_called()

    def test_missing_table_without_bopomofo_component_is_not_an_install(self):
        self.table.unlink()
        self.defaults.unlink()
        with self.assertRaisesRegex(tool.ApplyError, "注音組件"):
            self.apply()
        self.assertFalse(self.table.exists())
        self.assertFalse((self.root / "backups").exists())

    def test_bad_settings_stop_before_replacing_table(self):
        self.config.parent.mkdir(parents=True)
        self.config.write_bytes(b"{broken")
        with self.assertRaises(tool.ApplyError):
            self.apply()
        self.assertEqual(self.config.read_bytes(), b"{broken")
        self.replace.assert_not_called()
        self.restart.assert_not_called()

    def test_cancelled_uac_leaves_personal_settings_untouched(self):
        self.config.parent.mkdir(parents=True)
        original = self.defaults.read_bytes()
        self.config.write_bytes(original)
        self.replace.side_effect = PermissionError()
        with self.assertRaises(tool.ApplyError):
            self.apply()
        self.elevate.assert_called_once()
        self.assertEqual(self.config.read_bytes(), original)
        self.assertEqual(self.table.read_bytes(), self.old_table)
        self.restart.assert_not_called()

    def test_setting_changed_during_restart_prevents_success(self):
        self.config.parent.mkdir(parents=True)
        self.config.write_bytes(self.defaults.read_bytes())

        def change_settings(*args):
            self.config.write_text(json.dumps(dict(REQUIRED, showPhrase=True)), encoding="ascii")
            return {}

        self.restart.side_effect = change_settings
        with self.assertRaises(tool.ApplyError):
            self.apply()
        self.restart.assert_called_once()
        record = json.loads((self.backup_dir() / "apply-record.json").read_bytes())
        self.assertNotEqual(record["status"], "completed")


if __name__ == "__main__":
    unittest.main()
