#!/usr/bin/env python3
# Generated with AI assistance from Codex (GPT-6.1).
# SPDX-License-Identifier: MIT
"""Select threshold-qualified positions, then rank their characters by frequency.

Eligibility is measured against the immutable original source segment. Each
qualifying inversion contributes both endpoints to one pool for this segment.
Only those positions are refilled; eligibility rules are not per-move rules.
"""

import math


POLICY = {
    "ordinary_minimum_frequency_ratio": 2,
    "page_size": 9,
    "minimum_page_gain": 1,
    "minimum_promoted_lower_ppm": 1,
    "require_verified_compound_for_promotion": True,
    "require_coct_direction_agreement": True,
    "exclude_frozen_both_endpoints": True,
    "participant_scope": "Union of all qualifying original inversion endpoints in one source segment.",
    "ordering": "reading_lower_descending_stable_original",
    "eligibility_applies_to": "Pool membership; not each final movement.",
    "single_pass_disjoint_positions": False,
    "cross_source_swaps": False,
    "priority_window_limit": None,
    "maximum_distance": None,
    "maximum_swaps_per_reading": None,
    "mcbopomofo_usage": "Reference only; never a sorting key or eligibility reason.",
}


def _usable(item):
    """Keep uncertain/unverified or explicitly frozen records outside the pool."""
    if item.get("promotion_frozen"):
        return False
    lower, upper = item.get("lower"), item.get("upper")
    if lower is None or upper is None:
        return False
    if not (math.isfinite(lower) and math.isfinite(upper) and 0 <= lower <= upper):
        raise ValueError("Reading bounds must be finite, nonnegative, and ordered.")
    return True


def reorder_segment(candidates, evidence_by_char, mc_scores, offset=0):
    """Return a new source segment plus its eligibility and placement audit.

    All reported ranks are one-based positions in the complete reading list.
    ``eligible_pairs`` describe original inversion witnesses, not applied swaps.
    Stable frequency sorting can form cycles involving more than two positions.
    """
    original = list(candidates)
    if len(set(original)) != len(original):
        raise ValueError("Source segment candidates must be unique.")
    if not isinstance(offset, int) or offset < 0:
        raise ValueError("Source segment offset must be a nonnegative integer.")
    page_size = POLICY["page_size"]
    ratio_threshold = POLICY["ordinary_minimum_frequency_ratio"]
    usable = {c: _usable(evidence_by_char.get(c, {})) for c in original}
    selected, eligible_pairs = set(), []
    for early, donor in enumerate(original):
        donor_evidence = evidence_by_char.get(donor, {})
        if not usable[donor] or donor_evidence["upper"] <= 0:
            continue
        for late in range(early + 1, len(original)):
            if ((offset + late) // page_size - (offset + early) // page_size
                    < POLICY["minimum_page_gain"]):
                continue
            promoted = original[late]
            promoted_evidence = evidence_by_char.get(promoted, {})
            if not usable[promoted]:
                continue
            lower = promoted_evidence["lower"]
            if lower < POLICY["minimum_promoted_lower_ppm"]:
                continue
            if POLICY["require_verified_compound_for_promotion"] and not any(
                    len(word) > 1 for word in promoted_evidence.get("examples", [])):
                continue
            if (POLICY["require_coct_direction_agreement"]
                    and promoted_evidence.get("coct_lower", 0)
                    < donor_evidence.get("coct_upper", float("inf"))):
                continue
            ratio = lower / donor_evidence["upper"]
            if ratio < ratio_threshold:
                continue
            selected.update((early, late))
            eligible_pairs.append({
                "promoted": promoted, "promoted_from": offset + late + 1,
                "promoted_to": offset + early + 1,
                "demoted": donor, "demoted_from": offset + early + 1,
                "demoted_to": offset + late + 1,
                "conservative_frequency_ratio": ratio,
            })

    positions = sorted(selected)
    # Python's stable sort keeps original order for exactly equal frequencies.
    ranked = sorted((original[i] for i in positions),
                    key=lambda c: -evidence_by_char[c]["lower"])
    output = list(original)
    for index, char in zip(positions, ranked):
        output[index] = char
    final_rank = {char: offset + index + 1 for index, char in enumerate(output)}
    participants = []
    for index in positions:
        char = original[index]
        item = evidence_by_char[char]
        participant = {
            "character": char, "from_rank": offset + index + 1,
            "to_rank": final_rank[char], "frequency_lower": item["lower"],
            "frequency_upper": item["upper"], "evidence": dict(item),
        }
        if char in mc_scores:
            participant["mcbopomofo_score"] = mc_scores[char]
        participants.append(participant)
    moves = [item for item in participants if item["from_rank"] != item["to_rank"]]
    assert len(output) == len(original) and set(output) == set(original)
    assert all(output[i] == char for i, char in enumerate(original) if i not in selected)
    assert all(evidence_by_char[a]["lower"] >= evidence_by_char[b]["lower"]
               for a, b in zip(ranked, ranked[1:]))
    return output, {
        "ordering": POLICY["ordering"],
        "eligible_pairs": eligible_pairs,
        "participant_positions": [offset + index + 1 for index in positions],
        "participants": participants, "moves": moves,
        "eligible_pair_count": len(eligible_pairs),
        "participant_count": len(participants), "moved_count": len(moves),
    }
