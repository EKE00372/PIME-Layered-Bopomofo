# SPDX-License-Identifier: MIT
"""Published artifact and download-integrity checks; no installed PIME access."""
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock
from urllib.parse import quote
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts" / "541"))
import apply_bpmf
import download_sources
import prepare_sources
import release
import source_updates
from weighting import DEFAULT_VARIANTS


class ReleaseTests(unittest.TestCase):
    def test_trial_hashes_follow_weighted_inputs_only(self):
        manifest = json.loads(release.MANIFEST.read_bytes())
        previous = release.weighted_input_hashes(manifest)
        expected = manifest["expected_table_sha256"]
        digest = expected["541"]
        trials = set(DEFAULT_VARIANTS) - {"541"}
        for entry in manifest["downloads"]:
            with self.subTest(source=entry["path"]), mock.patch.dict(entry, sha256="changed"):
                wanted = set() if entry.get("source") == "mcbopomofo_web" else trials
                self.assertEqual(set(release.trials_to_refresh(manifest, previous, digest)), wanted)
        with mock.patch.dict(manifest["prepared_sha256"], index="changed"):
            self.assertEqual(set(release.trials_to_refresh(manifest, previous, digest)), trials)
        self.assertEqual(set(release.trials_to_refresh(manifest, previous, "changed")), trials)
        del expected["433"]
        self.assertEqual(release.trials_to_refresh(manifest, previous, digest), ["433"])

    def test_released_tables_and_manifests_agree(self):
        sources = json.loads((ROOT / "data/sources.json").read_text(encoding="utf-8"))
        checksums = []
        for profile in ("541", "mcbopomofo"):
            with self.subTest(profile=profile):
                release_path = ROOT / "data" / f"release-{profile}.json"
                release = json.loads(release_path.read_text(encoding="utf-8"))
                self.assertEqual(profile, release["profile"])
                if profile == "541":
                    self.assertEqual(DEFAULT_VARIANTS[profile], release["weights"])
                filename = "bpmf-{}.json".format(profile)
                payload = (ROOT / filename).read_bytes()
                digest = hashlib.sha256(payload).hexdigest()
                self.assertEqual(release["table"], {"path": filename, "bytes": len(payload), "sha256": digest})
                self.assertEqual(release["name"], json.loads(payload)["cname"])
                self.assertEqual(digest, sources["expected_table_sha256"][profile])
                checksums.append(digest + "  " + filename)
        self.assertEqual((ROOT / "data/SHA256SUMS").read_text().splitlines(), checksums)

    def test_released_runtime_tables_are_complete_and_have_no_private_use(self):
        expected_candidates = None
        for profile in ("541", "mcbopomofo"):
            filename = f"bpmf-{profile}.json"
            with self.subTest(filename=filename):
                payload = (ROOT / filename).read_bytes()
                summary = apply_bpmf.validate_table_bytes(payload, for_install=True)
                metadata = json.loads((ROOT / "data" / f"release-{profile}.json").read_bytes())
                for key in ("readings", "pairs", "unique_candidates"):
                    self.assertEqual(summary[key], metadata["summary"][key])
                table = json.loads(payload)
                candidates = {key: set(chars) for key, chars in table["chardefs"].items()}
                if expected_candidates is None:
                    expected_candidates = candidates
                else:
                    self.assertEqual(candidates, expected_candidates)
                for chars in table["chardefs"].values():
                    for char in chars:
                        code = ord(char)
                        self.assertFalse(0xE000 <= code <= 0xF8FF or 0xF0000 <= code <= 0xFFFFD
                                         or 0x100000 <= code <= 0x10FFFD)

    def test_single_bundle_contains_both_tables_and_unmodified_apply_scripts(self):
        with tempfile.TemporaryDirectory(prefix="pime-package-test-") as directory:
            output = Path(directory)
            release.package_releases(output)
            path = output / "PIME-Layered-Bopomofo.zip"
            self.assertEqual(list(output.iterdir()), [path])
            with ZipFile(path) as bundle:
                self.assertIsNone(bundle.testzip())
                unchanged = [
                    "apply_bpmf.py", "scripts/restart_pime.py", "LICENSE",
                    "bpmf-541.json", "bpmf-mcbopomofo.json",
                    "data/release-541.json", "data/release-mcbopomofo.json",
                ]
                self.assertCountEqual(bundle.namelist(), [*unchanged, "apply-bpmf.cmd", "README.md", "SHA256SUMS"])
                for name in unchanged:
                    with self.subTest(name=name):
                        self.assertEqual(bundle.read(name), (ROOT / name).read_bytes())
                launcher = (ROOT / "apply-bpmf.cmd").read_text(encoding="utf-8").replace("\n", "\r\n")
                self.assertEqual(bundle.read("apply-bpmf.cmd"), launcher.encode("utf-8"))
                self.assertEqual(bundle.read("SHA256SUMS").decode("ascii"), (ROOT / "data/SHA256SUMS").read_text())
                readme = bundle.read("README.md").decode("utf-8")
                for name in ("bpmf-541.json", "bpmf-mcbopomofo.json", "apply-bpmf.cmd"):
                    self.assertIn(name, readme)


class Response(io.BytesIO):
    def __init__(self, payload, status, headers=None):
        super().__init__(payload)
        self.status, self.headers = status, headers or {}


class SourceUpdateTests(unittest.TestCase):
    MOE_DIR = "https://language.moe.gov.tw/001/Upload/Files/site_content/M0001/respub/download/"

    def test_manual_versions_and_official_urls_need_no_page_lookup(self):
        cases = [
            ("coct", "1141208", "https://coct.naer.edu.tw/file/files/通用詞頻表 - 定稿1141208.xlsx"),
            ("moe", "2014_20260929", self.MOE_DIR + "dict_concised_2014_20260929.zip"),
        ]
        with mock.patch.object(source_updates, "urlopen", side_effect=AssertionError("unexpected lookup")):
            for source, version, url in cases:
                encoded = quote(url, safe=":/")
                for selection in (version, url, encoded):
                    with self.subTest(source=source, selection=selection):
                        self.assertEqual(source_updates.government_download(source, selection), (version, encoded))

    def test_rejects_missing_version_unofficial_urls_and_wrong_files(self):
        cases = [
            ("coct", ""), ("coct", "latest"), ("moe", "2014_2026"),
            ("coct", "/file/files/通用詞頻表 - 定稿1141208.xlsx"),
            ("coct", "https://example.invalid/通用詞頻表 - 定稿1141208.xlsx"),
            ("coct", "https://coct.naer.edu.tw/file/files/通用詞頻表 - 定稿111411208.xlsx"),
            ("moe", "http://language.moe.gov.tw/dict_concised_2014_20260929.zip"),
            ("moe", self.MOE_DIR + "dict_concised_pic_2014_20260929.zip"),
        ]
        with mock.patch.object(source_updates, "urlopen", side_effect=AssertionError("unexpected lookup")):
            for source, selection in cases:
                with self.subTest(selection=selection), self.assertRaises(ValueError):
                    source_updates.government_download(source, selection)

    def test_refresh_requires_a_value_for_each_update_and_otherwise_uses_pins(self):
        with mock.patch.object(release, "refresh_releases") as refresh, mock.patch("sys.stderr", io.StringIO()):
            for flag in ("--update-coct", "--update-moe"):
                with self.subTest(flag=flag):
                    with self.assertRaises(SystemExit) as error:
                        release.main(["refresh", "--download", flag])
                    self.assertEqual(error.exception.code, 2)
            refresh.assert_not_called()
            release.main(["refresh", "--download"])
            refresh.assert_called_once_with(mock.ANY, True, {})

    def test_explicit_version_updates_only_selected_source_and_its_checksum(self):
        raw = (ROOT / "data/sources.json").read_bytes()
        manifest, before = json.loads(raw), json.loads(raw)
        url = self.MOE_DIR + "dict_concised_2014_20260325.zip"
        metadata = {"bytes": 123, "sha256": "c" * 64}
        with tempfile.TemporaryDirectory() as directory, mock.patch.object(
            source_updates, "download_snapshot", return_value=metadata
        ) as download:
            cache = Path(directory).resolve()
            source_updates.update_sources(manifest, cache, {"moe": "2014_20260325"})
            entry = next(item for item in manifest["downloads"] if item.get("source") == "moe")
            download.assert_called_once_with(url, cache / "raw/dict_concised_2014_20260325.zip")
        self.assertEqual((entry["url"], entry["bytes"], entry["sha256"]), (url, 123, "c" * 64))
        self.assertEqual(manifest["sources"]["moe"]["version"], "2014_20260325")
        for snapshot in (manifest, before):
            snapshot["sources"].pop("moe")
            snapshot["downloads"] = [e for e in snapshot["downloads"] if e.get("source") != "moe"]
        self.assertEqual(manifest, before)

    def test_pime_ref_pins_all_four_downloads_to_one_commit(self):
        manifest = json.loads((ROOT / "data/sources.json").read_bytes())
        revision = "a" * 40
        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory).resolve()
            with mock.patch.object(source_updates, "get_text", return_value=json.dumps({"sha": revision})):
                with mock.patch.object(
                    source_updates, "download_snapshot", return_value={"bytes": 10, "sha256": "b" * 64}
                ) as download:
                    source_updates.update_sources(manifest, cache, {"pime": "test-branch"})
            self.assertEqual(download.call_count, 4)
        self.assertEqual(manifest["pime_revision"], revision)
        for entry in manifest["downloads"]:
            if entry["path"].startswith("pime/"):
                self.assertIn(f"/EasyIME/PIME/{revision}/", entry["url"])
                self.assertEqual((entry["bytes"], entry["sha256"]), (10, "b" * 64))

    def test_failed_generation_does_not_publish_downloaded_inputs(self):
        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory).resolve()
            cached_file = cache / "pime/bpmf.json"
            cached_file.parent.mkdir()
            cached_file.write_bytes(b"original input")

            def stage_input(manifest, staging, selections):
                new_input = staging / "pime/bpmf.json"
                new_input.parent.mkdir()
                new_input.write_bytes(b"new input")

            with mock.patch.object(release, "update_sources", side_effect=stage_input):
                with mock.patch.object(release, "generate_release_files", side_effect=ValueError("invalid source")):
                    with self.assertRaisesRegex(ValueError, "invalid source"):
                        release.refresh_releases(cache, False, {"pime": "test-branch"})
            self.assertEqual(cached_file.read_bytes(), b"original input")


class DownloadTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="pime-source-unit-")
        self.addCleanup(directory.cleanup)
        self.destination = Path(directory.name) / "source.bin"

    def entry(self, payload):
        return {"bytes": len(payload), "sha256": hashlib.sha256(payload).hexdigest(),
                "url": "https://example.invalid/fixed-source"}

    def test_verified_full_response_is_published(self):
        payload = b"original"
        with mock.patch.object(download_sources, "urlopen", return_value=Response(payload, 200)):
            download_sources.download(self.entry(payload), self.destination)
        self.assertEqual(self.destination.read_bytes(), payload)

    def test_download_refreshes_a_cache_for_a_new_pin(self):
        self.destination.write_bytes(b"old snapshot")
        payload = b"new snapshot"
        entry = dict(self.entry(payload), id="test source", path=self.destination.name)
        with mock.patch.object(download_sources, "urlopen", return_value=Response(payload, 200)):
            actual = download_sources.ensure_source(entry, self.destination.parent, True)
        self.assertEqual(actual.read_bytes(), payload)

    def test_multiple_partial_responses_are_assembled_in_order(self):
        first = b"a" * (1024 * 1024)
        payload = first + b"last"
        responses = [Response(first, 206, {"Content-Range": "bytes 0-1048575/1048580"}),
                     Response(b"last", 206, {"Content-Range": "bytes 1048576-1048579/1048580"})]
        with mock.patch.object(download_sources, "urlopen", side_effect=responses) as fetch:
            download_sources.download(self.entry(payload), self.destination)
        self.assertEqual(self.destination.read_bytes(), payload)
        self.assertEqual(fetch.call_args_list[1].args[0].headers["Range"],
                         "bytes=1048576-1048579")

    def test_new_snapshot_reads_size_and_hash_from_ranged_download(self):
        responses = [
            Response(b"abc", 206, {"Content-Range": "bytes 0-2/6"}),
            Response(b"def", 206, {"Content-Range": "bytes 3-5/6"}),
        ]
        with mock.patch.object(download_sources, "urlopen", side_effect=responses):
            metadata = download_sources.download_snapshot(self.entry(b"")["url"], self.destination)
        self.assertEqual(self.destination.read_bytes(), b"abcdef")
        self.assertEqual(metadata, {"bytes": 6, "sha256": hashlib.sha256(b"abcdef").hexdigest()})

    def assert_rejected(self, payload, response_factory):
        self.destination.write_bytes(b"previous snapshot")
        with mock.patch.object(download_sources, "urlopen", side_effect=lambda *a, **k: response_factory()), \
                mock.patch.object(download_sources.time, "sleep"):
            with self.assertRaises(ValueError):
                download_sources.download(self.entry(payload), self.destination)
        self.assertEqual(self.destination.read_bytes(), b"previous snapshot")
        self.assertFalse(self.destination.with_suffix(".bin.download").exists())

    def test_wrong_hash_does_not_replace_previous_snapshot(self):
        self.assert_rejected(b"right", lambda: Response(b"wrong", 200))

    def test_wrong_range_is_rejected(self):
        self.assert_rejected(b"four", lambda: Response(b"four", 206, {"Content-Range": "bytes 1-4/4"}))

    def test_truncated_response_is_rejected(self):
        self.assert_rejected(b"four", lambda: Response(b"fo", 206, {"Content-Range": "bytes 0-3/4"}))

    def test_invalid_counts_are_rejected(self):
        for text in ("-1", "0.5", "NaN", "Infinity"):
            with self.subTest(value=text), self.assertRaises(ValueError):
                prepare_sources.integer_count(text)
        self.assertEqual(prepare_sources.integer_count("100.0"), 100)


if __name__ == "__main__":
    unittest.main()
