#!/usr/bin/env python3
# Adapted from the original McBopomofo-ranked table experiment with Codex assistance.
# SPDX-License-Identifier: MIT
# Syllable encoding follows McBopomofoWeb's BopomofoSyllable.ts.
# Copyright (c) 2022 and onwards The McBopomofo Authors.
# The MIT notice is in the root LICENSE file.
"""Generate the pinned McBopomofo-ranked PIME table."""

import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from download_sources import ensure_source
from table_sources import json_bytes, load_pime_tables, require_coverage


POLICY = {
    "ordering": "reading_score_descending",
    "score_source": "mcbopomofo_web",
    "tie_breaker": "original_order",
    "unscored_candidates": "after_scored",
}


def read_web_data(path):
    text = path.read_text(encoding="utf-8-sig")
    start, end = text.find("`"), text.rfind("`")
    if start < 0 or start == end:
        raise ValueError("小麥注音 WebData.ts 缺少語言模型資料。")
    text = text[start + 1:end]
    # Decode one JavaScript template-literal escape layer, then JSON.
    text = re.sub(r"\\(.)", lambda m: {"n": "\n", "r": "\r", "t": "\t"}.get(m[1], m[1]), text)
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("小麥注音 WebData.ts 的語言模型格式不符。")
    result = {}
    for key, value in data.items():
        if len(key) != 2:
            continue
        if not isinstance(value, str):
            raise ValueError(f"小麥注音 {key!r} 的候選與分數格式不符。")
        values = value.split(" ")
        if len(values) % 2:
            raise ValueError(f"小麥注音 {key!r} 的候選與分數未成對。")
        pairs = {}
        for character, score in zip(values[::2], values[1::2]):
            if len(character) == 1:
                try:
                    number = float(score)
                except ValueError as exc:
                    raise ValueError(f"小麥注音 {key!r}「{character}」的分數無效：{score}") from exc
                if not math.isfinite(number):
                    raise ValueError(f"小麥注音 {key!r}「{character}」的分數無效：{score}")
                pairs[character] = max(number, pairs.get(character, number))
        result[key] = pairs
    # Count each (model key, character) once, even if its score is repeated.
    require_coverage("小麥注音單字分數", sum(map(len, result.values())), 14_840)
    return result


def encode_reading(reading):
    # Exact absoluteOrder format from McBopomofo's BopomofoSyllable.ts.
    consonants = "ㄅㄆㄇㄈㄉㄊㄋㄌㄍㄎㄏㄐㄑㄒㄓㄔㄕㄖㄗㄘㄙ"
    medials = "ㄧㄨㄩ"
    vowels = "ㄚㄛㄜㄝㄞㄟㄠㄡㄢㄣㄤㄥㄦ"
    tones = "ˊˇˋ˙"
    parts = [0, 0, 0, 0]
    occupied = set()
    for c in reading:
        for i, alphabet in enumerate((consonants, medials, vowels, tones)):
            if c in alphabet:
                if i in occupied:
                    return None
                occupied.add(i)
                parts[i] = alphabet.index(c) + 1
                break
        else:
            return None
    order = parts[0] + parts[1] * 22 + parts[2] * 88 + parts[3] * 1232
    return chr(48 + order % 79) + chr(48 + order // 79)


def model_source(cache, manifest, download_missing):
    entry = next(source for source in manifest["downloads"] if source.get("source") == "mcbopomofo_web")
    archived_path = cache / "raw/mcbopomofo-web/WebData.ts"
    if archived_path.is_file():
        archived = archived_path.read_bytes()
        if any(hashlib.sha256(payload).hexdigest() == entry["sha256"]
               for payload in (archived, archived.replace(b"\r\n", b"\n"))):
            return archived_path
    return ensure_source(entry, cache, download_missing)


def generate_table(cache, manifest, download_missing):
    for entry in manifest["downloads"]:
        if entry["path"].startswith("pime/"):
            ensure_source(entry, cache, download_missing)
    cases, metadata = load_pime_tables(cache)
    scores = read_web_data(model_source(cache, manifest, download_missing))
    chardefs = {}
    matched_pairs = matched_readings = 0
    has_distinct_scores = False
    for key, reading, segments in cases:
        original = [character for segment in segments for character in segment]
        reading_scores = scores.get(encode_reading(reading), {})
        matches = [reading_scores[char] for char in original if char in reading_scores]
        matched_pairs += len(matches)
        matched_readings += bool(matches)
        if len(set(matches)) > 1:
            has_distinct_scores = True
        chardefs[key] = sorted(original, key=lambda char: (char not in reading_scores,
                                                           -reading_scores.get(char, 0)))
    require_coverage("小麥注音與 PIME 同音同字配對", matched_pairs, 14_366)
    require_coverage("小麥注音與 PIME 匹配的讀音", matched_readings, 1_334)
    if not has_distinct_scores:
        raise ValueError("小麥注音的所有同音候選都只有同分資料，請檢查分數格式。")
    return json_bytes(dict(metadata, cname="小麥注音排序方案",
                           ename="FrequencyIntegratedBopomofo", chardefs=chardefs))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", type=Path, default=ROOT / "data/cache")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "build")
    parser.add_argument("--download", action="store_true",
                        help="Download missing PIME sources and language model.")
    parser.add_argument("--verify-release", action="store_true",
                        help="Compare with the released bpmf-mcbopomofo.json.")
    args = parser.parse_args(argv)
    manifest = json.loads((ROOT / "data/sources.json").read_text(encoding="utf-8"))
    payload = generate_table(args.cache_dir.resolve(), manifest, args.download)
    digest = hashlib.sha256(payload).hexdigest()
    if digest != manifest["expected_table_sha256"]["mcbopomofo"]:
        raise ValueError("Generated table differs from the recorded McBopomofo profile: " + digest)
    if args.verify_release and payload != (ROOT / "bpmf-mcbopomofo.json").read_bytes():
        raise ValueError("The released table differs from the generated McBopomofo profile.")
    target = args.output_dir.resolve() / "mcbopomofo/bpmf.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(payload)
    print("mcbopomofo: {} ({} pairs)".format(digest, json.loads(payload)["cincount"]["totalchardefs"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
