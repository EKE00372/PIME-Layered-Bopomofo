# SPDX-License-Identifier: MIT
"""Reject unusable ranking inputs before publishing a refreshed snapshot."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts/541"))

import generate_bpmf as weighted
import parse_moe_readings as moe
from mcbopomofo import generate_bpmf as mc
from table_sources import require_coverage


class DictionaryTests(unittest.TestCase):
    def test_coverage_allows_ten_percent_loss_and_rounds_up(self):
        require_coverage("test", 90, 100)
        require_coverage("test", 120, 100)
        with self.assertRaisesRegex(ValueError, "90.*91"):
            require_coverage("test", 90, 101)

    def test_missing_header_or_shifted_columns(self):
        self.check_invalid_rows([{"A": "字", "G": "ㄗˋ"}], "欄名", with_header=False)
        for column in ("A", "G", "I", "N", "O"):
            headings = dict(moe.READING_HEADINGS)
            headings.pop(column)
            with self.subTest(column=column), self.assertRaisesRegex(ValueError, column + " 欄"):
                moe.validate_headings(headings)

    def test_rejected_workbook_can_be_removed_during_exception_cleanup(self):
        # The updater removes its temporary directory before the exception reaches the CLI.
        with self.assertRaisesRegex(ValueError, "G 欄"), tempfile.TemporaryDirectory() as temp:
            workbook = Path(temp) / "dictionary.xlsx"
            ns = moe.NS["m"]
            with ZipFile(workbook, "w") as archive:
                archive.writestr("xl/sharedStrings.xml", f'<sst xmlns="{ns}"/>')
                archive.writestr("xl/workbook.xml", f'<workbook xmlns="{ns}"><sheets/></workbook>')
                archive.writestr("xl/worksheets/sheet1.xml",
                                 f'<worksheet xmlns="{ns}"><row r="1"><c r="A1"><v>字詞名</v></c>'
                                 '<c r="G1"><v>漢語拼音</v></c></row></worksheet>')
            with mock.patch.object(moe, "WORKBOOK", workbook), mock.patch.object(moe, "ROOT", Path(temp)):
                moe.main()

    def check_invalid_rows(self, data, message, *, with_header=True):
        headings = dict(moe.READING_HEADINGS, G=" 注音\n一式 ")
        rows = [(n, row, []) for n, row in enumerate(data, 2)]
        if with_header:
            rows.insert(0, (1, headings, []))
        with tempfile.TemporaryDirectory() as temp, mock.patch.object(moe, "ROOT", Path(temp)), \
                mock.patch.object(moe, "iter_rows", return_value=iter(rows)):
            with self.assertRaisesRegex(ValueError, message):
                moe.main()
            self.assertEqual(list(Path(temp).iterdir()), [])

    def test_missing_second_reading_cannot_create_a_false_unique_reading(self):
        self.check_invalid_rows([{"A": "行", "G": "ㄒㄧㄥˊ"}, {"A": "行", "G": ""}], "第 3 列")

    def test_empty_unusable_or_truncated_dictionary(self):
        for rows in ([], [{"A": "音", "G": "yin"}], [{"A": "音", "G": "ㄧㄣ"}]):
            with self.subTest(rows=rows):
                self.check_invalid_rows(rows, "唯一讀音字詞")

    def test_empty_reading_index_cannot_generate_a_541_table(self):
        words = {"音": {"written_count": 1, "spoken_count": 1, "news_count": 1}}
        inputs = ([("up", "ㄧㄣ", [["音"], [], []])], {}, words, {}, {}, {})
        with self.assertRaisesRegex(ValueError, "國教院詞表配對"):
            weighted.generate_profile("541", inputs, *weighted.project_genres(words))

    def test_matching_words_without_any_pime_reading_support(self):
        words = {"音": {"written_count": 1, "spoken_count": 1, "news_count": 1}}
        inputs = ([("u4", "ㄧˋ", [["意"], [], []])], {}, words, {}, {}, {})
        evidence = ({}, {"音": 1_000_000}, {}, {}, {}, 36_501)
        with mock.patch.object(weighted.readings, "reading_evidence", return_value=evidence), \
                self.assertRaisesRegex(ValueError, "多字詞讀音佐證"):
            weighted.generate_profile("541", inputs, *weighted.project_genres(words))


class McBopomofoTests(unittest.TestCase):
    def read_model(self, data):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "WebData.ts"
            path.write_text("const data = `" + json.dumps(data, ensure_ascii=False) + "`;", encoding="utf-8")
            return mc.read_web_data(path)

    def test_empty_or_truncated_model(self):
        for data in ({}, {"abcd": "注音 -1"}, {"ab": "字 -1"}):
            with self.subTest(data=data), self.assertRaisesRegex(ValueError, "單字分數"):
                self.read_model(data)

    def test_rejects_invalid_scores(self):
        for score in ("NaN", "Infinity", "-Infinity", "missing"):
            with self.subTest(score=score), self.assertRaisesRegex(ValueError, "分數無效"):
                self.read_model({"ab": "字 " + score})

    def generate(self, cases, scores):
        with mock.patch.object(mc, "load_pime_tables", return_value=(cases, {})), \
                mock.patch.object(mc, "model_source"), mock.patch.object(mc, "read_web_data", return_value=scores):
            return mc.generate_table(Path(), {"downloads": []}, False)

    def test_counts_only_matching_reading_and_character(self):
        cases = [("u4", "ㄧˋ", [["意", "易"], [], []])]
        for reading, char, count in (("ㄧ", "意", 0), ("ㄧˋ", "音", 0), ("ㄧˋ", "意", 1)):
            with self.subTest(reading=reading, char=char), self.assertRaisesRegex(
                ValueError, f"同音同字配對只有 {count} 筆"
            ):
                self.generate(cases, {mc.encode_reading(reading): {char: -1}})

    def test_many_hits_on_one_reading_do_not_mask_missing_readings(self):
        chars = [chr(0x4e00 + i) for i in range(14_000)]
        with self.assertRaisesRegex(ValueError, "匹配的讀音"):
            self.generate([("u4", "ㄧˋ", [chars, [], []])],
                          {mc.encode_reading("ㄧˋ"): dict.fromkeys(chars, -1)})

    def test_uniform_model_is_rejected_but_ties_and_unscored_candidates_are_allowed(self):
        cases = [("u4", "ㄧˋ", [list("意義異驛"), [], []])]
        scores = {mc.encode_reading("ㄧˋ"): dict.fromkeys("義異驛", -2)}
        with mock.patch.object(mc, "require_coverage"):
            with self.assertRaisesRegex(ValueError, "同分"):
                self.generate(cases, scores)
            scores[mc.encode_reading("ㄧˋ")]["驛"] = -1
            data = json.loads(self.generate(cases, scores))
        self.assertEqual(data["chardefs"]["u4"], list("驛義異意"))
