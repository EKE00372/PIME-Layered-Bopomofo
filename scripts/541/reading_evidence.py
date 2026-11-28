#!/usr/bin/env python3
# Extracted from the original PIME layered-bpmf experiment.
# Implementation generated with AI assistance from Codex (GPT-6.1).
# SPDX-License-Identifier: MIT
from collections import Counter, defaultdict
import math
import re




def reading_evidence(word_frequencies, unique_words, all_readings, character_records):
    """Retain unassigned frequency; do not normalize it out of heteronyms.

    All word frequencies contribute to the per-character denominator, including
    ambiguous single-character words and words absent from the reading lexicon.
    Only fully aligned, unique official readings contribute assigned evidence.
    """
    legal = defaultdict(set)
    for word, variants in all_readings.items():
        for syllables in variants:
            if len(word) == len(syllables):
                for char, reading in zip(word, syllables):
                    legal[char].add(reading)
    # Some official heteronyms redirect to a different character headword.
    # For example 万/mo4 refers to 萬/wan4, and 糸/mi4 refers to 絲/si1.
    # Treat those documented readings as possible allocations, not as zero.
    for char, records in character_records.items():
        for record in records:
            for reading in re.findall(r"[\u3105-\u3129\u02d9\u02ca\u02c7\u02cb]+", record["related_readings_raw"]):
                if any("ㄅ" <= char <= "ㄩ" for char in reading):
                    legal[char].add(reading.replace("˙", "") + ("˙" if "˙" in reading else ""))
    total, assigned = Counter(), Counter()
    support = defaultdict(Counter)
    word_examples = defaultdict(list)
    matched_words = 0
    for word, item in word_frequencies.items():
        frequency = float(item["mean_per_million"])
        if not math.isfinite(frequency) or frequency < 0:
            raise ValueError("Invalid official word frequency")
        for char in word:
            total[char] += frequency
        syllables = unique_words.get(word)
        if not syllables or len(word) != len(syllables):
            continue
        if len(word) == 1 and len(legal[word]) != 1:
            continue
        matched_words += 1
        for char, reading in zip(word, syllables):
            support[char][reading] += frequency
            assigned[char] += frequency
            if frequency > 0:
                word_examples[char, reading].append((frequency, word))
    for char in total:
        if assigned[char] > total[char] + max(1e-8, total[char] * 1e-10):
            raise ValueError("Assigned evidence exceeds total frequency")
    return legal, total, assigned, support, word_examples, matched_words


def bounds(char, reading, frequencies, evidence):
    legal, total, assigned, support, examples, _ = evidence
    frequency = frequencies.get(char)
    if frequency is None or frequency <= 0 or reading not in legal.get(char, ()):
        return {"status": "unverified_or_no_frequency", "lower": None, "upper": None}
    if len(legal[char]) == 1:
        return {"status": "single_official_reading", "lower": frequency,
                "upper": frequency, "character_ppm": frequency,
                "coct_lower": support[char][reading], "coct_upper": total[char],
                "examples": [word for _, word in sorted(examples[char, reading], reverse=True)[:6]]}
    if total[char] <= 0:
        return {"status": "no_word_evidence", "lower": 0.0,
                "upper": frequency, "character_ppm": frequency,
                "coct_lower": 0.0, "coct_upper": 0.0, "examples": []}
    known = support[char][reading]
    unknown = max(0.0, total[char] - assigned[char])
    return {
        "status": "heteronym_interval_estimate", "character_ppm": frequency,
        "lower": frequency * known / total[char],
        "upper": frequency * min(1.0, (known + unknown) / total[char]),
        "word_frequency_total": total[char], "assigned_this_reading": known,
        "unassigned_word_frequency": unknown,
        "coct_lower": known, "coct_upper": known + unknown,
        "examples": [word for _, word in sorted(examples[char, reading], reverse=True)[:6]],
    }
