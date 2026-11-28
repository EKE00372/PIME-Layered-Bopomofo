#!/usr/bin/env python3
# Extracted from the original PIME layered-bpmf experiment.
# Implementation generated with AI assistance from Codex (GPT-6.1).
# SPDX-License-Identifier: MIT
from collections import Counter
import math


GENRES = ('written', 'spoken', 'news')
DEFAULT_VARIANTS = {
    '433': {'written': .4, 'spoken': .3, 'news': .3},
    '532': {'written': .5, 'spoken': .3, 'news': .2},
    '442': {'written': .4, 'spoken': .4, 'news': .2},
    '541': {'written': .5, 'spoken': .4, 'news': .1},
    '550': {'written': .5, 'spoken': .5, 'news': .0},
}

def validate_weights(weights):
    if set(weights) != set(GENRES):
        raise ValueError('Weights must specify written, spoken and news.')
    if any(not math.isfinite(v) or v < 0 for v in weights.values()) or not math.isclose(sum(weights.values()),1,abs_tol=1e-12):
        raise ValueError('Weights must be finite, nonnegative and sum to one.')


def project_genres(words):
    counts = {g:Counter() for g in GENRES}
    metadata = {}
    for word,item in words.items():
        if not word:
            raise ValueError('Word entries cannot be empty.')
        multiplicity = Counter(word)
        for genre in GENRES:
            count = item[genre+'_count']
            if type(count) is not int or count < 0:
                raise ValueError('Raw word counts must be nonnegative integers.')
            for char,repeat in multiplicity.items():
                counts[genre][char] += count*repeat
    rates = {}
    for genre in GENRES:
        denominator = sum(counts[genre].values())
        if denominator <= 0:
            raise ValueError('Every genre needs a positive projected character denominator.')
        rates[genre] = {c:n*1e6/denominator for c,n in counts[genre].items()}
        metadata[genre] = {'projected_character_tokens':denominator,
                           'retained_word_tokens':sum(v[genre+'_count'] for v in words.values()),
                           'observed_characters':sum(n>0 for n in counts[genre].values())}
        assert math.isclose(sum(rates[genre].values()),1e6,rel_tol=1e-12)
    return rates,metadata


def mix_character_rates(rates,weights):
    validate_weights(weights)
    keys = set().union(*(set(rates[g]) for g in GENRES))
    return {c:sum(weights[g]*rates[g].get(c,0) for g in GENRES) for c in keys}


def mix_word_evidence(words,metadata,weights):
    validate_weights(weights)
    for genre in GENRES:
        if metadata[genre]['projected_character_tokens'] <= 0:
            raise ValueError('Projected character denominators must be positive.')
    return {w:{'mean_per_million':sum(weights[g]*item[g+'_count']*1e6/metadata[g]['projected_character_tokens'] for g in GENRES)}
            for w,item in words.items()}
