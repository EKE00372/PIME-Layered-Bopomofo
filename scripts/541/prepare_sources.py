#!/usr/bin/env python3
# Publication workflow adapted with AI assistance from Codex.
# SPDX-License-Identifier: MIT
"""Fetch pinned original files and build ignored local analysis indexes."""
import argparse
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import parse_moe_readings as moe
from download_sources import ensure_source, sha
from table_sources import json_bytes


WORD_COUNT_COLUMNS = (("written", "C"), ("spoken", "F"), ("news", "I"))
WORD_COUNT_HEADINGS = {"B": "詞", "C": "書面語詞頻", "F": "口語詞頻", "I": "新聞詞頻"}
PREPARED_FILES = (
    "coct-word-counts.json",
    "word-unique-readings.json",
    "word-readings-all.json",
    "character-reading-records.json",
)


def integer_count(value):
    number = Decimal(value)
    if not number.is_finite() or number < 0 or number != number.to_integral_value():
        raise ValueError("Invalid nonnegative word count: " + value)
    return int(number)


def prepare_word_counts(workbook):
    words = {}
    for number, row, _ in moe.iter_rows(workbook):
        if number == 1:
            headings = {column: "".join(moe.excel_text(row.get(column, "")).split())
                        for column in WORD_COUNT_HEADINGS}
            if headings != WORD_COUNT_HEADINGS:
                raise ValueError("The COCT workbook has unexpected word-count columns.")
            continue
        if not row.get("B"):
            continue
        word = moe.excel_text(row["B"]).strip()
        if word in words:
            raise ValueError("Duplicate COCT word: " + word)
        words[word] = {genre + "_count": integer_count(row[column]) for genre, column in WORD_COUNT_COLUMNS}
    if not words:
        raise ValueError("The COCT workbook contains no words.")
    return {"words": words}


def prepare_snapshot(cache, manifest, download_missing, *, refresh=False):
    for entry in manifest["downloads"]:
        if entry.get("source") != "mcbopomofo_web":
            ensure_source(entry, cache, download_missing)
    coct_entry = next(entry for entry in manifest["downloads"] if entry.get("source") == "coct")
    moe_entry = next(entry for entry in manifest["downloads"] if entry.get("source") == "moe")
    prepared = cache / "prepared"
    prepared.mkdir(parents=True, exist_ok=True)
    archive = cache / moe_entry["path"]
    workbook = archive.with_suffix(".xlsx")
    with zipfile.ZipFile(archive) as package:
        members = [name for name in package.namelist() if name.endswith(".xlsx")]
        if len(members) != 1:
            raise ValueError("Expected one dictionary workbook in the original archive.")
        payload = package.read(members[0])
    workbook_hash = hashlib.sha256(payload).hexdigest()
    if not refresh and workbook_hash != manifest["moe_workbook_sha256"]:
        raise ValueError("Dictionary workbook SHA-256 mismatch.")
    if workbook.is_file() and sha(workbook) != workbook_hash and not refresh:
        raise ValueError("Cached dictionary workbook has changed.")
    if refresh or not workbook.is_file():
        workbook.write_bytes(payload)
    counts = prepare_word_counts(cache / coct_entry["path"])
    (prepared / "coct-word-counts.json").write_bytes(json_bytes(counts))
    moe.ROOT, moe.WORKBOOK, moe.NAME = prepared, workbook, archive.stem
    moe.main(download_url=moe_entry["url"])
    prepared_hashes = {name: sha(prepared / name) for name in PREPARED_FILES}
    if not refresh and prepared_hashes != manifest["prepared_sha256"]:
        raise ValueError("Prepared source indexes differ from the pinned snapshot.")
    return {"moe_workbook_sha256": workbook_hash, "prepared_sha256": prepared_hashes}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", type=Path, default=ROOT / "data/cache")
    parser.add_argument("--download", action="store_true",
                        help="Fetch pinned sources whose local copy is missing or out of date.")
    args = parser.parse_args(argv)
    manifest = json.loads((ROOT / "data/sources.json").read_text(encoding="utf-8"))
    prepare_snapshot(args.cache_dir.resolve(), manifest, args.download)
    print("All original sources and local indexes passed SHA-256 verification.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
