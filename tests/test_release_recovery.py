# SPDX-License-Identifier: MIT
"""Exercise release recovery and clean builds in isolated directories."""
from hashlib import sha256
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import release


class ReleaseRecoveryTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        (self.root / "unrelated.tmp").write_bytes(b"keep")

    def snapshot(self):
        return {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}

    def test_preflight_rejects_a_new_destination_before_writing_anything(self):
        first, second = self.root / "one", self.root / "two"
        second.write_bytes(b"other writer")
        before = self.snapshot()
        with mock.patch.object(Path, "replace") as replace, self.assertRaises(RuntimeError):
            release.replace_release_files({first: None, second: None}, {first: b"a", second: b"b"})
        replace.assert_not_called()
        self.assertEqual(self.snapshot(), before)

    def test_interrupt_after_replace_restores_the_just_written_file(self):
        first, second = self.root / "table.json", self.root / "report.html"
        first.write_bytes(b"old")
        before = self.snapshot()
        replace = Path.replace

        def interrupt(source, destination):
            result = replace(source, destination)
            if destination == first and first.read_bytes() == b"new":
                raise KeyboardInterrupt
            return result

        with mock.patch.object(Path, "replace", interrupt), self.assertRaises(KeyboardInterrupt):
            release.replace_release_files({first: b"old", second: None}, {first: b"new", second: b"html"})
        self.assertEqual(self.snapshot(), before)

    def test_concurrent_edit_during_publication_is_preserved(self):
        first, second = self.root / "first", self.root / "second"
        replace = Path.replace

        def edit_second(source, destination):
            result = replace(source, destination)
            if destination == first:
                second.write_bytes(b"other writer")
            return result

        with mock.patch.object(Path, "replace", edit_second), self.assertRaises(RuntimeError):
            release.replace_release_files({first: None, second: None}, {first: b"a", second: b"b"})
        self.assertFalse(first.exists())
        self.assertEqual(second.read_bytes(), b"other writer")

    def test_locked_second_zip_restores_or_removes_first_zip(self):
        first, second = (self.root / f"PIME-Layered-Bopomofo-{p}.zip" for p in release.PROFILES)
        second.write_bytes(b"previous second")
        replace = Path.replace

        def lock_second(source, destination):
            if destination == second:
                self.assertTrue(first.read_bytes().startswith(b"PK"))
                raise PermissionError("second ZIP locked")
            return replace(source, destination)

        for exists in (False, True):
            with self.subTest(first_exists=exists):
                if exists:
                    first.write_bytes(b"previous first")
                before = self.snapshot()
                with mock.patch.object(Path, "replace", lock_second), self.assertRaises(PermissionError):
                    release.package_releases(self.root)
                self.assertEqual(self.snapshot(), before)

    def test_failed_restore_keeps_recovery_copy_and_restores_other_files(self):
        first, second, third = (self.root / name for name in ("a", "b", "c"))
        originals = {first: b"original a", second: b"original b", third: b"original c"}
        for path, content in originals.items():
            path.write_bytes(content)
        before = self.snapshot()
        replace = Path.replace

        def lock_during_restore(source, destination):
            if destination == third or (destination == second and source.read_bytes() == originals[second]):
                raise PermissionError("locked")
            return replace(source, destination)

        with mock.patch.object(Path, "replace", lock_during_restore), self.assertRaises(RuntimeError) as error:
            release.replace_release_files(originals, dict.fromkeys(originals, b"new"))
        after = self.snapshot()
        self.assertEqual(after[first], before[first])
        self.assertEqual(after[third], before[third])
        backups = [p for p in after.keys() - before.keys() if after[p] == originals[second]]
        self.assertEqual(len(backups), 1)
        self.assertIn(str(backups[0]), str(error.exception))

    def test_refresh_from_manifest_only_rebuilds_both_packages(self):
        # Stand in for the large corpus. Exercise real release metadata, reports and ZIPs.
        payloads = {p: path.read_bytes() for p, path in release.TABLES.items()}
        tables = {p: self.root / path.name for p, path in release.TABLES.items()}
        records = {p: self.root / path.name for p, path in release.RECORDS.items()}
        manifest = self.root / "sources.json"
        manifest.write_bytes(release.MANIFEST.read_bytes())
        checksums = self.root / "SHA256SUMS"
        reports = self.root / "diffs"
        reports.mkdir()
        (reports / "bpmf-541.html").write_bytes(b"stale report")
        report = dict(weights=release.weighted.DEFAULT_VARIANTS["541"], policy={},
                      projection_metadata={}, summary={})
        with (
            mock.patch.multiple(release, MANIFEST=manifest, TABLES=tables, RECORDS=records,
                                CHECKSUMS=checksums, REPORT_DIR=reports),
            mock.patch.object(release, "prepare_snapshot", return_value={}),
            mock.patch.object(release.weighted, "load_inputs", return_value=([], {}, {})),
            mock.patch.object(release.weighted, "project_genres", return_value=({}, {})),
            mock.patch.object(release.weighted, "generate_profile", return_value=(payloads["541"], report)) as generate,
            mock.patch.object(release.mcbopomofo, "generate_table", return_value=payloads["mcbopomofo"]),
        ):
            release.refresh_releases(self.root / "cache", True)
            generate.assert_called_once_with("541", mock.ANY, mock.ANY, mock.ANY)
            release.package_releases(self.root)
            for profile, table in tables.items():
                self.assertEqual(table.read_bytes(), payloads[profile])
                record = json.loads(records[profile].read_bytes())
                self.assertEqual(record["schema_version"], 1)
                self.assertIn("policy", record)
                html = release.report_path(table).read_text(encoding="utf-8")
                self.assertIn("無舊版可比較", html)
                self.assertIn(sha256(payloads[profile]).hexdigest(), html)
                self.assertTrue((self.root / f"PIME-Layered-Bopomofo-{profile}.zip").is_file())

            tables["541"].unlink()
            before = self.snapshot()
            with self.assertRaises(FileNotFoundError):
                release.package_releases(self.root)
            self.assertEqual(self.snapshot(), before)
            release.refresh_releases(self.root / "cache", True)
            before = payloads["mcbopomofo"]
            expected = release.render_report(release.compare_tables(before, before))
            self.assertEqual(release.report_path(tables["mcbopomofo"]).read_bytes(), expected)
            self.assertIn("無舊版可比較", release.report_path(tables["541"]).read_text(encoding="utf-8"))

    def test_failed_fixed_refresh_does_not_publish_cache_changes(self):
        cache = self.root / "cache"
        cache.mkdir()
        (cache / "index").write_bytes(b"old")
        before = self.snapshot()

        def fail_generation(staging, download, manifest, previous_inputs):
            (staging / "index").write_bytes(b"new")
            raise KeyboardInterrupt

        with mock.patch.object(release, "generate_release_files", fail_generation), \
                self.assertRaises(KeyboardInterrupt):
            release.refresh_releases(cache, True)
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(list(cache.glob("source-update-*")))
