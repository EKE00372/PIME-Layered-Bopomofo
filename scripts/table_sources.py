#!/usr/bin/env python3
# Extracted from the original PIME layered-bpmf experiment.
# Implementation generated with AI assistance from Codex (GPT-6.1).
# SPDX-License-Identifier: MIT
from __future__ import annotations

from collections import Counter
import importlib.util
import json
import math


SOURCE_FILES = ("bpmf.json", "thphonetic.json", "CnsPhonetic.json")
SOURCE_NAMES = ("traditional", "terry", "cns")


def require_coverage(metric, count, reference):
    """Compare against a reviewed snapshot, never the data being refreshed."""
    minimum = math.ceil(reference * 0.90)
    if count < minimum:
        raise ValueError(f"{metric}只有 {count:,} 筆，低於最低要求 {minimum:,} 筆"
                         f"（基準 {reference:,} 筆的 90%）。請檢查來源格式與版本。")


def is_private_use(character: str) -> bool:
    codepoint = ord(character)
    return (
        0xE000 <= codepoint <= 0xF8FF
        or 0xF0000 <= codepoint <= 0xFFFFD
        or 0x100000 <= codepoint <= 0x10FFFD
    )


def ordered_unique(values):
    """Remove duplicates while preserving their first source occurrence."""
    return list(dict.fromkeys(values))


def clean_table(source: dict, allowed_keys: set[str]):
    """Filter invalid keycodes and PUA candidates; report every discarded pair."""
    filtered = {}
    statistics = Counter()
    invalid_keys = {"too_long": [], "unsupported_characters": [], "empty": []}
    raw_chardefs = source["chardefs"]
    statistics["raw_keys"] = len(raw_chardefs)
    statistics["raw_pairs"] = sum(map(len, raw_chardefs.values()))
    for key, candidates in raw_chardefs.items():
        if not key:
            reason = "empty"
        elif len(key) > 4:
            reason = "too_long"
        elif not set(key).issubset(allowed_keys):
            reason = "unsupported_characters"
        else:
            reason = None
        if reason:
            invalid_keys[reason].append(key)
            statistics["filtered_invalid_key_pairs"] += len(candidates)
            continue
        retained = []
        seen = set()
        for character in candidates:
            if len(character) != 1:
                statistics["filtered_non_single_codepoint_pairs"] += 1
            elif is_private_use(character):
                statistics["filtered_pua_pairs"] += 1
            elif character in seen:
                statistics["filtered_duplicate_pairs"] += 1
            else:
                retained.append(character)
                seen.add(character)
        if retained:
            filtered[key] = retained
        else:
            statistics["empty_keys_after_filtering"] += 1
    statistics["retained_keys"] = len(filtered)
    statistics["retained_pairs"] = sum(map(len, filtered.values()))
    statistics["retained_unique_candidates"] = len(
        {character for values in filtered.values() for character in values}
    )
    excluded = sum(
        statistics[name]
        for name in (
            "filtered_invalid_key_pairs",
            "filtered_non_single_codepoint_pairs",
            "filtered_pua_pairs",
            "filtered_duplicate_pairs",
        )
    )
    if statistics["retained_pairs"] + excluded != statistics["raw_pairs"]:
        raise ValueError("Source filtering accounting does not balance")
    for name in (
        "filtered_invalid_key_pairs", "filtered_non_single_codepoint_pairs",
        "filtered_pua_pairs", "filtered_duplicate_pairs", "empty_keys_after_filtering",
    ):
        statistics.setdefault(name, 0)
    return filtered, {"counts": dict(statistics), "invalid_keys": invalid_keys}


def load_pime_tables(cache):
    """Return the candidates for each reading and the shared runtime table metadata."""
    sources = [json.loads((cache / "pime" / name).read_text(encoding="utf-8-sig"))
               for name in SOURCE_FILES]
    base = sources[0]
    if any(source["keynames"] != base["keynames"] for source in sources[1:]):
        raise ValueError("The source key mappings differ.")
    cleaned = [clean_table(source, set(base["keynames"]))[0]
               for source in sources]
    cases = []
    for key in sorted(set().union(*(set(source) for source in cleaned))):
        seen, segments = set(), []
        for source in cleaned:
            segment = [char for char in source.get(key, []) if char not in seen]
            seen.update(segment)
            segments.append(segment)
        cases.append((key, "".join(base["keynames"][c] for c in key), segments))
    converter_path = cache / "pime/cintojson.py"
    spec = importlib.util.spec_from_file_location("pinned_pime_classifier", converter_path)
    converter = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(converter)
    classifier = converter.CinToJson()
    for key, _, segments in cases:
        for segment in segments:
            for char in segment:
                classifier.getCharSet(key, char)
    classifier.cincount["totalchardefs"] = sum(
        len(segment) for _, _, segments in cases for segment in segments)
    metadata = {"keynames": base["keynames"], "selkey": base["selkey"],
                "cincount": dict(classifier.cincount), "dupchardefs": {}, "privateuse": {}}
    return cases, metadata


def json_bytes(value: dict, *, pretty=False) -> bytes:
    options = {"ensure_ascii": False, "sort_keys": True}
    if pretty:
        options["indent"] = 2
    else:
        options["separators"] = (",", ":")
    return (json.dumps(value, **options) + "\n").encode("utf-8")
