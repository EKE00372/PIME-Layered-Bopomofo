# SPDX-License-Identifier: MIT
"""Check per-reading ranks, page boundaries and publication of local reports."""
from hashlib import sha256
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import release
from table_diff import compare_tables, render_report


def table(entries, name="注音"):
    return json.dumps({
        "cname": name, "keynames": {"u": "ㄧ", "4": "ˋ", "6": "ˊ"},
        "chardefs": {key: list(chars) for key, chars in entries.items()},
    }, ensure_ascii=False).encode()


class TableDiffTests(unittest.TestCase):
    def test_name_change_only_and_safe_embedding(self):
        before = table({"u4": "意義"})
        after = table({"u4": "意義"}, "</script><b>新版</b>")
        diff = compare_tables(before, after)
        self.assertEqual(diff["rows"], [])
        self.assertFalse(any(diff["summary"].values()))
        self.assertEqual(diff["new"]["sha256"], sha256(after).hexdigest())
        html = render_report(diff).decode()
        self.assertNotIn("</script><b>", html)
        self.assertIn(r"\u003c/script>", html)
        self.assertNotIn("__TABLE_DIFF_JSON__", html)

    def test_reading_changes_are_not_global_character_changes(self):
        before = table({"u": "一衣", "u4": "意義"})
        after = table({"u6": "一移", "u4": "意移"})
        diff = compare_tables(before, after)
        self.assertEqual(diff["added_readings"], ["ㄧˊ"])
        self.assertEqual(diff["removed_readings"], ["ㄧ"])
        self.assertEqual(diff["summary"], {
            "changed_readings": 3, "added_characters": 1, "removed_characters": 2,
            "added_pairs": 3, "removed_pairs": 3, "first9_slots": 5, "first18_slots": 5,
            "moved": 0, "cross_page": 0, "large_moves": 0,
        })
        for row in diff["rows"]:
            self.assertIsNone(row["delta"])
            self.assertEqual(row["unique"], row["char"] != "一")
            self.assertEqual(row["new"] is None, row["new_page"] is None)
            self.assertEqual(row["old"] is None, row["old_page"] is None)

    def test_swaps_across_ninth_and_eighteenth_slots(self):
        chars = list("意義異易億亦益翼議役藝驛疫逸譯毅憶液奕")
        swapped = chars.copy()
        for index in (8, 17):
            swapped[index], swapped[index+1] = swapped[index+1], swapped[index]
        diff = compare_tables(table({"u4": chars}), table({"u4": swapped}))
        counts = diff["summary"]
        self.assertEqual((counts["first9_slots"], counts["first18_slots"]), (1, 3))
        self.assertEqual((counts["moved"], counts["cross_page"], counts["large_moves"]), (4, 4, 0))
        self.assertEqual({r["delta"] for r in diff["rows"]}, {-1, 1})

    def test_large_move_and_unfilled_tail(self):
        original = "意義異易億亦益翼議驛"
        before = table({"u4": original})
        after = table({"u4": "驛" + original[:-1] + "役"})
        diff = compare_tables(before, after)
        first = diff["rows"][0]
        self.assertEqual((first["char"], first["reading"], first["key"]), ("驛", "ㄧˋ", "u4"))
        self.assertEqual((first["old"], first["new"], first["delta"]), (10, 1, 9))
        self.assertEqual((first["old_page"], first["new_page"]), (2, 1))
        self.assertEqual(diff["summary"]["large_moves"], 1)
        self.assertEqual(diff["summary"]["first18_slots"], 11)
        self.assertEqual(diff["summary"]["moved"], 10)
        self.assertEqual(render_report(diff), render_report(compare_tables(before, after)))

    def test_both_reports_use_their_own_pre_refresh_tables(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            tables = {p: root / f"bpmf-{p}.json" for p in release.PROFILES}
            originals = {tables["541"]: table({"u4": "意義"}), tables["mcbopomofo"]: table({"u4": "義意"})}
            for path, payload in originals.items():
                path.write_bytes(payload)
            new = table({"u4": "易義意"})
            updates = dict.fromkeys(originals, new)
            with mock.patch.object(release, "REPORT_DIR", root), mock.patch.object(release, "TABLES", tables):
                release.publish_with_reports(originals.copy(), updates)
            for path, before in originals.items():
                self.assertEqual(path.read_bytes(), new)
                self.assertEqual(path.with_suffix(".html").read_bytes(), render_report(compare_tables(before, new)))

    def test_report_failure_does_not_publish_tables_or_replace_previous_reports(self):
        before, after = table({"u4": "意義"}), table({"u4": "義意"})
        with mock.patch.object(release, "render_report", side_effect=[b"first", ValueError("template")]), \
                mock.patch.object(release, "replace_release_files") as publish:
            with self.assertRaisesRegex(ValueError, "template"):
                release.publish_with_reports(dict.fromkeys(release.TABLES.values(), before),
                                             dict.fromkeys(release.TABLES.values(), after))
            publish.assert_not_called()

    def test_diff_command_only_writes_a_local_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = release.TABLES.values()
            with mock.patch.object(release, "refresh_releases") as refresh:
                release.main(["diff", str(a), str(b), "--output-dir", tmp])
                refresh.assert_not_called()
            html = (Path(tmp) / "comparison.html").read_bytes()
            self.assertIn(sha256(a.read_bytes()).hexdigest().encode(), html)
            self.assertIn(sha256(b.read_bytes()).hexdigest().encode(), html)
            self.assertNotIn(str(ROOT).encode(), html)
