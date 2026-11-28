#!/usr/bin/env python3
# Generated with AI assistance from Codex (GPT-6.1).
# SPDX-License-Identifier: MIT
"""Synthetic checks for COCT count projection and requested genre weights.

These tests never generate, apply, or restart an installed PIME table.
Set PIME_COCT_TRIAL_MODULE to test a staging generator before publication.
"""
import copy
import importlib.util
import math
import os
from pathlib import Path
import sys
import unittest

sys.dont_write_bytecode = True
MODULE = Path(os.environ.get(
    'PIME_COCT_TRIAL_MODULE',
    str(Path(__file__).resolve().parents[1] / 'scripts/541/weighting.py')))
spec = importlib.util.spec_from_file_location('coct_trial_under_test', MODULE)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
GENRES = ('written', 'spoken', 'news')


def counts(written, spoken, news):
    # Deliberately inconsistent display ppm: raw counts must drive projection.
    result = {g + '_count': n for g, n in zip(GENRES, (written, spoken, news))}
    result.update({g + '_per_million': 999999999 for g in GENRES})
    result['mean_per_million'] = 999999999
    return result


class ProjectionTests(unittest.TestCase):
    def test_repeated_characters_and_word_length_set_character_denominator(self):
        words = {'甲甲': counts(3, 1, 1), '乙': counts(2, 1, 1)}
        rates, _ = m.project_genres(words)
        # Written has eight character tokens: 甲 occurs six times, 乙 twice.
        self.assertAlmostEqual(rates['written']['甲'], 750000)
        self.assertAlmostEqual(rates['written']['乙'], 250000)

    def test_overlapping_words_accumulate_each_character(self):
        words = {'甲乙': counts(3, 2, 1), '乙': counts(2, 1, 1)}
        rates, _ = m.project_genres(words)
        self.assertAlmostEqual(rates['written']['甲'], 375000)
        self.assertAlmostEqual(rates['written']['乙'], 625000)

    def test_each_genre_normalizes_to_one_million_independently(self):
        words = {'甲乙': counts(100, 2, 50), '乙乙丙': counts(3, 40, 2)}
        rates, _ = m.project_genres(words)
        for genre in GENRES:
            with self.subTest(genre=genre):
                self.assertAlmostEqual(sum(rates[genre].values()), 1000000, places=6)

    def test_zero_count_character_contributes_no_rate(self):
        words = {'甲': counts(2, 0, 0), '乙': counts(0, 3, 0),
                 '丙': counts(0, 0, 4), '丁': counts(0, 0, 0)}
        rates, metadata = m.project_genres(words)
        for genre in GENRES:
            self.assertEqual(rates[genre].get('丁', 0), 0)
        mixed = m.mix_word_evidence(words, metadata, m.DEFAULT_VARIANTS['433'])
        self.assertEqual(mixed['丁']['mean_per_million'], 0)

    def test_empty_genre_cannot_be_silently_normalized(self):
        with self.assertRaises(ValueError):
            m.project_genres({'甲': counts(1, 0, 1)})

    def test_projection_and_mixing_do_not_mutate_inputs(self):
        words = {'甲乙': counts(3, 2, 1), '乙乙': counts(2, 1, 5)}
        before = copy.deepcopy(words)
        rates, metadata = m.project_genres(words)
        rates_before, metadata_before = copy.deepcopy(rates), copy.deepcopy(metadata)
        weights = dict(m.DEFAULT_VARIANTS['532'])
        weights_before = dict(weights)
        m.mix_character_rates(rates, weights)
        m.mix_word_evidence(words, metadata, weights)
        self.assertEqual(words, before)
        self.assertEqual(rates, rates_before)
        self.assertEqual(metadata, metadata_before)
        self.assertEqual(weights, weights_before)


class WeightTests(unittest.TestCase):
    def setUp(self):
        # Very unequal raw sizes must not override the requested genre weights.
        self.words = {'甲': counts(90000, 0, 0), '乙': counts(0, 1, 0),
                      '丙': counts(0, 0, 7)}
        self.rates, self.metadata = m.project_genres(self.words)

    def test_requested_ratios_are_exactly_written_spoken_news(self):
        expected = {
            '433': {'written': .4, 'spoken': .3, 'news': .3},
            '532': {'written': .5, 'spoken': .3, 'news': .2},
            '442': {'written': .4, 'spoken': .4, 'news': .2},
            '541': {'written': .5, 'spoken': .4, 'news': .1},
            '550': {'written': .5, 'spoken': .5, 'news': .0},
        }
        self.assertEqual(m.DEFAULT_VARIANTS, expected)

    def test_raw_corpus_size_does_not_override_mix(self):
        for name, weights in m.DEFAULT_VARIANTS.items():
            mixed = m.mix_character_rates(self.rates, weights)
            with self.subTest(variant=name):
                for char, genre in zip('甲乙丙', GENRES):
                    self.assertAlmostEqual(mixed[char], weights[genre] * 1000000)
                self.assertAlmostEqual(sum(mixed.values()), 1000000, places=6)

    def test_pure_genre_mix_is_supported(self):
        weights = {'written': 1.0, 'spoken': 0.0, 'news': 0.0}
        mixed = m.mix_character_rates(self.rates, weights)
        self.assertAlmostEqual(mixed['甲'], 1000000)
        self.assertEqual(mixed.get('乙', 0), 0)
        self.assertEqual(mixed.get('丙', 0), 0)

    def test_word_evidence_uses_character_denominators(self):
        words = {'甲乙': counts(1, 2, 3), '丙': counts(1, 1, 1)}
        _, metadata = m.project_genres(words)
        weights = {'written': .4, 'spoken': .3, 'news': .3}
        mixed = m.mix_word_evidence(words, metadata, weights)
        # Each genre character denominator is respectively 3, 5, and 7.
        expected = 1000000 * (.4 * 1 / 3 + .3 * 2 / 5 + .3 * 3 / 7)
        self.assertAlmostEqual(mixed['甲乙']['mean_per_million'], expected)

    def test_word_and_character_mixing_have_identical_character_mass(self):
        words = {'甲乙': counts(8, 1, 3), '乙乙丙': counts(2, 7, 1),
                 '甲丁': counts(0, 2, 9)}
        rates, metadata = m.project_genres(words)
        for name, weights in m.DEFAULT_VARIANTS.items():
            expected = m.mix_character_rates(rates, weights)
            effective_words = m.mix_word_evidence(words, metadata, weights)
            reconstructed = {}
            for word, item in effective_words.items():
                for char in word:
                    reconstructed[char] = reconstructed.get(char, 0) + item['mean_per_million']
            with self.subTest(variant=name):
                self.assertEqual(set(expected), set(reconstructed))
                for char in expected:
                    self.assertAlmostEqual(expected[char], reconstructed[char], places=7)

    def test_invalid_weights_are_rejected_by_both_mix_functions(self):
        invalid = [
            {'written': -.1, 'spoken': .6, 'news': .5},
            {'written': .4, 'spoken': .3, 'news': .2},
            {'written': 0, 'spoken': 0, 'news': 0},
            {'written': math.nan, 'spoken': .3, 'news': .3},
            {'written': math.inf, 'spoken': .3, 'news': .3},
        ]
        for weights in invalid:
            with self.subTest(weights=weights):
                with self.assertRaises(ValueError):
                    m.mix_character_rates(self.rates, weights)
                with self.assertRaises(ValueError):
                    m.mix_word_evidence(self.words, self.metadata, weights)

    def test_each_tenth_transferred_from_news_to_spoken_is_linear(self):
        words = {'甲乙': counts(8, 1, 3), '乙乙丙': counts(2, 7, 1),
                 '甲丁': counts(0, 2, 9)}
        rates, _ = m.project_genres(words)
        mixtures = {name: m.mix_character_rates(rates, m.DEFAULT_VARIANTS[name])
                    for name in ('532', '541', '550')}
        for earlier, later in (('532', '541'), ('541', '550')):
            for char in mixtures[later]:
                with self.subTest(earlier=earlier, later=later, char=char):
                    self.assertAlmostEqual(
                        mixtures[later][char] - mixtures[earlier][char],
                        .1 * (rates['spoken'].get(char, 0) - rates['news'].get(char, 0)),
                        places=7)
        self.assertAlmostEqual(sum(mixtures['550'].values()), 1000000, places=6)


class ReadingAllocationTests(unittest.TestCase):
    def test_ambiguous_reading_mass_remains_unknown_in_same_units(self):
        engine_path = Path(__file__).resolve().parents[1] / 'scripts/541/reading_evidence.py'
        engine_spec = importlib.util.spec_from_file_location('coct_test_reading_engine', engine_path)
        engine = importlib.util.module_from_spec(engine_spec)
        engine_spec.loader.exec_module(engine)
        words = {'嗎': counts(1000, 1000, 1000), '嗎啡': counts(1, 1, 1)}
        rates, metadata = m.project_genres(words)
        weights = m.DEFAULT_VARIANTS['433']
        effective = m.mix_word_evidence(words, metadata, weights)
        frequencies = m.mix_character_rates(rates, weights)
        evidence = engine.reading_evidence(
            effective, {'嗎啡': ['ㄇㄚˇ', 'ㄈㄟ']},
            {'嗎': [['ㄇㄚ˙'], ['ㄇㄚˇ']], '嗎啡': [['ㄇㄚˇ', 'ㄈㄟ']]}, {})
        bounds = engine.bounds('嗎', 'ㄇㄚˇ', frequencies, evidence)
        self.assertAlmostEqual(bounds['lower'], 1000000 / 1002, places=7)
        self.assertAlmostEqual(bounds['upper'], 1001 * 1000000 / 1002, places=7)
        self.assertAlmostEqual(bounds['unassigned_word_frequency'], 1000 * 1000000 / 1002, places=7)

    def test_news_only_character_is_unknown_and_stays_in_its_candidate_slot(self):
        scripts = Path(__file__).resolve().parents[1] / 'scripts/541'
        engine_spec = importlib.util.spec_from_file_location('zero_news_readings', scripts / 'reading_evidence.py')
        engine = importlib.util.module_from_spec(engine_spec)
        engine_spec.loader.exec_module(engine)
        pool_spec = importlib.util.spec_from_file_location('zero_news_pool', scripts / 'frequency_pool_priority.py')
        pool = importlib.util.module_from_spec(pool_spec)
        pool_spec.loader.exec_module(pool)
        words = {'甲甲': counts(100, 100, 0), '乙': counts(1, 1, 0),
                 '丙': counts(0, 0, 200)}
        rates, metadata = m.project_genres(words)
        frequencies = m.mix_character_rates(rates, m.DEFAULT_VARIANTS['550'])
        effective = m.mix_word_evidence(words, metadata, m.DEFAULT_VARIANTS['550'])
        self.assertEqual(frequencies['丙'], 0)
        self.assertEqual(effective['丙']['mean_per_million'], 0)
        unique = {'甲甲': ['ㄅ', 'ㄅ'], '乙': ['ㄅ'], '丙': ['ㄅ']}
        all_readings = {word: [reading] for word, reading in unique.items()}
        evidence = engine.reading_evidence(effective, unique, all_readings, {})
        bounds = {char: engine.bounds(char, 'ㄅ', frequencies, evidence) for char in '甲乙丙'}
        self.assertIsNone(bounds['丙']['lower'])
        self.assertIsNone(bounds['丙']['upper'])
        candidates = [chr(0x3400 + i) for i in range(20)]
        candidates[0], candidates[9], candidates[19] = '乙', '丙', '甲'
        by_char = {char: {'lower': None, 'upper': None} for char in candidates}
        by_char.update(bounds)
        result, report = pool.reorder_segment(candidates, by_char, {})
        self.assertEqual(result[0], '甲')
        self.assertEqual(result[19], '乙')
        self.assertEqual(result[9], '丙')
        self.assertNotIn(10, report['participant_positions'])
        self.assertEqual(set(result), set(candidates))
        self.assertEqual(len(result), len(candidates))

    def test_news_only_compound_does_not_supply_positive_reading_support(self):
        scripts = Path(__file__).resolve().parents[1] / 'scripts/541'
        engine_spec = importlib.util.spec_from_file_location('zero_news_compound_readings', scripts / 'reading_evidence.py')
        engine = importlib.util.module_from_spec(engine_spec)
        engine_spec.loader.exec_module(engine)
        pool_spec = importlib.util.spec_from_file_location('zero_news_compound_pool', scripts / 'frequency_pool_priority.py')
        pool = importlib.util.module_from_spec(pool_spec)
        pool_spec.loader.exec_module(pool)
        words = {'甲': counts(2, 2, 0), '甲乙': counts(0, 0, 10),
                 '丙': counts(1, 1, 0)}
        rates, metadata = m.project_genres(words)
        frequencies = m.mix_character_rates(rates, m.DEFAULT_VARIANTS['550'])
        effective = m.mix_word_evidence(words, metadata, m.DEFAULT_VARIANTS['550'])
        self.assertEqual(effective['甲乙']['mean_per_million'], 0)
        unique = {'甲': ['ㄅ'], '甲乙': ['ㄅ', 'ㄅ'], '丙': ['ㄅ']}
        all_readings = {word: [reading] for word, reading in unique.items()}
        evidence = engine.reading_evidence(effective, unique, all_readings, {})
        promoted = engine.bounds('甲', 'ㄅ', frequencies, evidence)
        donor = engine.bounds('丙', 'ㄅ', frequencies, evidence)
        self.assertEqual(promoted['examples'], ['甲'])
        self.assertFalse(any(len(word) > 1 for word in promoted['examples']))
        self.assertAlmostEqual(promoted['lower'] / donor['upper'], 2)
        candidates = [chr(0x3500 + i) for i in range(20)]
        candidates[0], candidates[19] = '丙', '甲'
        by_char = {char: {'lower': None, 'upper': None} for char in candidates}
        by_char.update({'甲': promoted, '丙': donor})
        result, report = pool.reorder_segment(candidates, by_char, {})
        self.assertEqual(result, candidates)
        self.assertEqual(report['eligible_pairs'], [])


if __name__ == '__main__':
    unittest.main()
