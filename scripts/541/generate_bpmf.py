#!/usr/bin/env python3
# Architecture and ordering requirements specified by the user.
# Adapted from the original experiment with AI assistance from Codex.
# SPDX-License-Identifier: MIT
"""Generate the pinned Bopomofo profiles without accessing installed PIME."""
import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import frequency_pool_priority as pool
import reading_evidence as readings
import table_sources as tables
from weighting import (DEFAULT_VARIANTS, mix_character_rates,
                       mix_word_evidence, project_genres)


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def verify_file(path, expected):
    if not path.is_file():
        raise ValueError("Missing input: {}. Run scripts/541/prepare_sources.py first.".format(path))
    if sha(path) != expected:
        raise ValueError("Input SHA-256 differs from the pinned snapshot: {}".format(path))


def load_inputs(cache, manifest):
    for entry in manifest["downloads"]:
        if entry.get("source") != "mcbopomofo_web":
            verify_file(cache / entry["path"], entry["sha256"])
    for name, expected in manifest["prepared_sha256"].items():
        verify_file(cache / "prepared" / name, expected)
    cases, metadata = tables.load_pime_tables(cache)
    prepared = cache / "prepared"
    return (cases, metadata, load(prepared / "coct-word-counts.json")["words"],
            load(prepared / "word-unique-readings.json"),
            load(prepared / "word-readings-all.json"),
            load(prepared / "character-reading-records.json"))


def generate_profile(label, inputs, rates, projection):
    cases, metadata, words, unique, all_readings, records = inputs
    weights = DEFAULT_VARIANTS[label]
    frequencies = mix_character_rates(rates, weights)
    evidence = readings.reading_evidence(
        mix_word_evidence(words, projection, weights), unique, all_readings, records)
    # The dictionary can still parse while no longer matching the corpus or PIME.
    tables.require_coverage("教育部讀音與國教院詞表配對", evidence[-1], 36_501)
    if not all(math.isclose(value, evidence[1][char], rel_tol=1e-10, abs_tol=1e-8)
               for char, value in frequencies.items()):
        raise ValueError("Reading evidence and character frequency use different units.")
    merged, pools, moves = {}, [], []
    supported_pairs = 0
    for key, reading, segments in cases:
        original = [char for segment in segments for char in segment]
        by_char = {char: readings.bounds(char, reading, frequencies, evidence)
                   for char in original}
        for char, item in by_char.items():
            if item.get("lower") is not None and item["lower"] > item["upper"]:
                gap = item["lower"] - item["upper"]
                if gap > max(1e-10, abs(item["upper"]) * 1e-10):
                    raise ValueError("Reversed reading bounds: {} {}".format(char, reading))
                item["lower"] = item["upper"]
        # Preserve the original historical-only freeze, including both endpoints.
        for char in original:
            if any(len(word) > 1 for word in by_char[char].get("examples", ())):
                supported_pairs += 1
                continue
            matching = [entry for entry in records.get(char, [])
                        if entry["syllables"] == [reading]]
            if matching and all(entry["definition_raw"].lstrip().startswith("古代")
                                for entry in matching):
                by_char[char]["promotion_frozen"] = "Inherited historical-only protection; fixed position."
        result, offset = [], 0
        for source, segment in zip(tables.SOURCE_NAMES, segments):
            reordered, block = pool.reorder_segment(segment, by_char, offset=offset)
            result.extend(reordered)
            if block["participant_positions"]:
                block.update(key=key, reading=reading, source=source, offset=offset)
                for move in block["moves"]:
                    move.update(key=key, reading=reading, source=source)
                pools.append(block)
                moves.extend(block["moves"])
            offset += len(segment)
        if len(result) != len(original) or set(result) != set(original):
            raise ValueError("The generated table changed the candidate set.")
        merged[key] = result
    tables.require_coverage("有多字詞讀音佐證的 PIME 候選", supported_pairs, 4_908)
    cname = "541權重排序方案" if label == "541" else "注音（書口新" + label + "・2倍字頻試算）"
    table = dict(metadata, cname=cname, ename="COCTWeightedPool" + label, chardefs=merged)
    report = {
        "profile": label, "weights": weights, "policy": pool.POLICY,
        "projection_metadata": projection,
        "summary": {"readings": len(merged), "pairs": sum(map(len, merged.values())),
                    "unique_candidates": len({c for chars in merged.values() for c in chars}),
                    "qualifying_pairs": sum(len(block["eligible_pairs"]) for block in pools),
                    "participating_candidates": sum(len(block["participants"]) for block in pools),
                    "changed_positions_from_original": len(moves),
                    "changed_readings_from_original": len({move["key"] for move in moves}),
                    "source_changed_positions": dict(Counter(move["source"] for move in moves))},
        "pools": pools, "moves": moves,
    }
    return tables.json_bytes(table), report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--variant", choices=list(DEFAULT_VARIANTS) + ["all"], default="541")
    parser.add_argument("--cache-dir", type=Path, default=ROOT / "data/cache")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "build")
    parser.add_argument("--verify-release", action="store_true",
                        help="Also compare profile 541 with the released bpmf-541.json.")
    args = parser.parse_args(argv)
    if args.verify_release and args.variant not in ("541", "all"):
        parser.error("--verify-release requires profile 541 or all.")
    manifest = load(ROOT / "data/sources.json")
    inputs = load_inputs(args.cache_dir.resolve(), manifest)
    rates, projection = project_genres(inputs[2])
    labels = list(DEFAULT_VARIANTS) if args.variant == "all" else [args.variant]
    for label in labels:
        payload, report = generate_profile(label, inputs, rates, projection)
        digest = hashlib.sha256(payload).hexdigest()
        if digest != manifest["expected_table_sha256"][label]:
            raise ValueError("Generated table differs from the recorded {} profile: {}".format(label, digest))
        if args.verify_release and label == "541" and payload != (ROOT / "bpmf-541.json").read_bytes():
            raise ValueError("The released table differs from the generated profile 541.")
        target = args.output_dir.resolve() / label
        target.mkdir(parents=True, exist_ok=True)
        report["sha256"] = digest
        report["sources"] = manifest
        (target / "bpmf.json").write_bytes(payload)
        (target / "report.json").write_bytes(tables.json_bytes(report, pretty=True))
        print("{}: {} ({} pairs)".format(label, digest, report["summary"]["pairs"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
