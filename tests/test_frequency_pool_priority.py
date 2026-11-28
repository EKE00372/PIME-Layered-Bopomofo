# Generated with AI assistance from Codex (GPT-6.1).
# SPDX-License-Identifier: MIT
"""Pure synthetic tests for threshold admission and frequency pool ordering."""
import copy
import importlib.util
from pathlib import Path
import sys
import unittest

sys.dont_write_bytecode = True
MODULE = Path(__file__).resolve().parents[1] / 'scripts/541/frequency_pool_priority.py'
spec = importlib.util.spec_from_file_location("frequency_pool_priority_tests", MODULE)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class FrequencyPoolTests(unittest.TestCase):
    def setUp(self):
        self.saved_policy = m.POLICY.copy()
        m.POLICY["ordinary_minimum_frequency_ratio"] = 2

    def tearDown(self):
        m.POLICY.clear()
        m.POLICY.update(self.saved_policy)

    def prepare(self, size):
        chars = [chr(0x3400 + i) for i in range(size)]
        return chars, {c: {"lower": None, "upper": None} for c in chars}

    def known(self, frequency, upper=None, word_lower=None, word_upper=None,
              compound=True, frozen=False, character_ppm=None):
        upper = frequency if upper is None else upper
        result = {"lower": frequency, "upper": upper,
                  "coct_lower": frequency if word_lower is None else word_lower,
                  "coct_upper": upper if word_upper is None else word_upper,
                  "examples": ["測試"] if compound else ["字"]}
        if frozen:
            result["promotion_frozen"] = "fixture"
        if character_ppm is not None:
            result["character_ppm"] = character_ppm
        return result

    def assert_pool_contract(self, chars, evidence, output, report, offset=0):
        ranks = report["participant_positions"]
        self.assertEqual(ranks, sorted(set(ranks)))
        indexes = [rank - offset - 1 for rank in ranks]
        self.assertEqual(len(output), len(chars))
        self.assertEqual(set(output), set(chars))
        expected = list(chars)
        ordered = sorted((chars[i] for i in indexes), key=lambda c: -evidence[c]["lower"])
        for index, char in zip(indexes, ordered):
            expected[index] = char
        self.assertEqual(output, expected)
        participants = report["participants"]
        self.assertEqual([item["character"] for item in participants], [chars[i] for i in indexes])
        for item in participants:
            char = item["character"]
            self.assertEqual(item["from_rank"], chars.index(char) + offset + 1)
            self.assertEqual(item["to_rank"], output.index(char) + offset + 1)
            self.assertEqual(item["frequency_lower"], evidence[char]["lower"])
            self.assertEqual(item["frequency_upper"], evidence[char]["upper"])
        self.assertEqual(report["moves"], [item for item in participants if item["from_rank"] != item["to_rank"]])

    def test_fluorine_pool_frequency_order_replaces_nearest_pair(self):
        for threshold in (2, 4):
            with self.subTest(threshold=threshold):
                m.POLICY["ordinary_minimum_frequency_ratio"] = threshold
                chars, e = self.prepare(45)
                chars[23], chars[29], chars[44] = "郛", "茯", "氟"
                e.update({"郛": self.known(.009424206258911433, word_lower=0, word_upper=0),
                          "茯": self.known(1.1923084372818613, word_lower=.0894307916703863,
                                         word_upper=1.1976081645362342, compound=False),
                          "氟": self.known(2.538278159438044, word_lower=1.8978860234227466,
                                         word_upper=2.4660887890530376)})
                output, report = m.reorder_segment(chars, e, {})
                self.assertEqual([output[i] for i in (23,29,44)], ["氟", "茯", "郛"])
                self.assertEqual(report["participant_positions"], [24,30,45] if threshold == 2 else [24,45])
                self.assert_pool_contract(chars, e, output, report)

    def test_all_qualified_endpoints_form_pool_and_allow_three_cycle(self):
        chars, e = self.prepare(19)
        e[chars[0]], e[chars[9]], e[chars[18]] = self.known(1), self.known(.1), self.known(100)
        output, report = m.reorder_segment(chars, e, {})
        self.assertEqual(report["participant_positions"], [1,10,19])
        self.assertEqual(len(report["eligible_pairs"]), 2)
        self.assertEqual([output[i] for i in (0,9,18)], [chars[18],chars[0],chars[9]])
        self.assertEqual(len(report["moves"]), 3)
        self.assert_pool_contract(chars,e,output,report)

    def test_higher_frequency_wins_even_when_originally_further_back(self):
        chars,e=self.prepare(20)
        e[chars[1]],e[chars[10]],e[chars[19]]=self.known(.1),self.known(10),self.known(20)
        output,report=m.reorder_segment(chars,e,{})
        self.assertEqual([output[i] for i in (1,10,19)],[chars[19],chars[10],chars[1]])
        self.assertEqual(len(report["eligible_pairs"]),3)
        self.assert_pool_contract(chars,e,output,report)

    def test_all_participants_sorted_not_only_witness_pair(self):
        chars,e=self.prepare(21)
        e[chars[1]],e[chars[8]],e[chars[20]]=self.known(.25),self.known(.5),self.known(4)
        output,report=m.reorder_segment(chars,e,{})
        self.assertEqual([output[i] for i in (1,8,20)],[chars[20],chars[8],chars[1]])
        self.assertEqual(report["participant_positions"],[2,9,21])
        self.assert_pool_contract(chars,e,output,report)

    def test_reading_lower_not_character_total_drives_order(self):
        chars,e=self.prepare(20)
        e[chars[1]]=self.known(.1)
        e[chars[10]]=self.known(2,upper=1000,character_ppm=1000)
        e[chars[19]]=self.known(3,character_ppm=3)
        output,report=m.reorder_segment(chars,e,{})
        self.assertEqual([output[i] for i in (1,10,19)],[chars[19],chars[10],chars[1]])
        self.assert_pool_contract(chars,e,output,report)

    def test_equal_lower_frequency_uses_stable_original_order(self):
        chars,e=self.prepare(19)
        e[chars[0]],e[chars[1]],e[chars[18]]=self.known(1),self.known(1),self.known(100)
        output,report=m.reorder_segment(chars,e,{})
        self.assertEqual([output[i] for i in (0,1,18)],[chars[18],chars[0],chars[1]])
        self.assert_pool_contract(chars,e,output,report)

    def test_uncertain_donor_upper_can_block_pool_admission(self):
        chars,e=self.prepare(12)
        e[chars[1]],e[chars[10]]=self.known(.01,upper=10),self.known(10)
        output,report=m.reorder_segment(chars,e,{})
        self.assertEqual(output,chars)
        self.assertEqual(report["participant_positions"],[])

    def test_unknown_bound_on_either_endpoint_excludes_it(self):
        for role in ("donor","promoted"):
            for field in ("lower","upper"):
                with self.subTest(role=role,field=field):
                    chars,e=self.prepare(12)
                    e[chars[1]],e[chars[10]]=self.known(1),self.known(10)
                    e[chars[1 if role=="donor" else 10]][field]=None
                    output,report=m.reorder_segment(chars,e,{})
                    self.assertEqual(output,chars)
                    self.assertEqual(report["participant_positions"],[])

    def test_frozen_reading_excluded_as_promoted_and_donor(self):
        for role in ("donor","promoted"):
            with self.subTest(role=role):
                chars,e=self.prepare(12)
                e[chars[1]],e[chars[10]]=self.known(1),self.known(10)
                e[chars[1 if role=="donor" else 10]]["promotion_frozen"]="fixture"
                output,report=m.reorder_segment(chars,e,{})
                self.assertEqual(output,chars)
                self.assertEqual(report["participant_positions"],[])

    def test_coct_counterevidence_blocks_admission(self):
        chars,e=self.prepare(12)
        e[chars[1]],e[chars[10]]=self.known(1,word_upper=100),self.known(10,word_lower=2)
        output,report=m.reorder_segment(chars,e,{})
        self.assertEqual(output,chars)
        self.assertEqual(report["eligible_pairs"],[])

    def test_compound_witness_required_for_pair_promoter(self):
        chars,e=self.prepare(12)
        e[chars[1]],e[chars[10]]=self.known(1),self.known(10,compound=False)
        output,report=m.reorder_segment(chars,e,{})
        self.assertEqual(output,chars)
        self.assertEqual(report["eligible_pairs"],[])

    def test_single_character_only_donor_may_enter_through_verified_promoter(self):
        chars,e=self.prepare(12)
        e[chars[1]],e[chars[10]]=self.known(1,compound=False),self.known(10)
        output,report=m.reorder_segment(chars,e,{})
        self.assertEqual(output[1],chars[10])
        self.assertEqual(report["participant_positions"],[2,11])
        self.assert_pool_contract(chars,e,output,report)

    def test_minimum_promoted_frequency_blocks_admission(self):
        chars,e=self.prepare(12)
        e[chars[1]],e[chars[10]]=self.known(.01),self.known(.999)
        output,report=m.reorder_segment(chars,e,{})
        self.assertEqual(output,chars)
        self.assertEqual(report["eligible_pairs"],[])

    def test_ratio_threshold_is_inclusive_and_uses_reading_lower(self):
        for lower,count in ((1.999,0),(2,1)):
            with self.subTest(lower=lower):
                chars,e=self.prepare(12)
                e[chars[1]],e[chars[10]]=self.known(.01,upper=1),self.known(lower,upper=100)
                output,report=m.reorder_segment(chars,e,{})
                self.assertEqual(len(report["eligible_pairs"]),count)
                self.assert_pool_contract(chars,e,output,report)

    def test_same_page_alone_does_not_admit_candidates(self):
        chars,e=self.prepare(9)
        e[chars[1]],e[chars[8]]=self.known(.01),self.known(100)
        output,report=m.reorder_segment(chars,e,{})
        self.assertEqual(output,chars)
        self.assertEqual(report["participant_positions"],[])

    def test_pool_fill_can_move_within_page_after_cross_page_admission(self):
        chars,e=self.prepare(10)
        e[chars[0]],e[chars[1]],e[chars[9]]=self.known(1),self.known(.5),self.known(10)
        output,report=m.reorder_segment(chars,e,{})
        self.assertEqual(report["participant_positions"],[1,2,10])
        self.assertEqual([output[i] for i in (0,1,9)],[chars[9],chars[0],chars[1]])
        self.assertEqual(next(x for x in report["moves"] if x["character"]==chars[0])["to_rank"],2)
        self.assert_pool_contract(chars,e,output,report)

    def test_page_offset_uses_full_candidate_list_positions(self):
        chars,e=self.prepare(4)
        e[chars[1]],e[chars[3]]=self.known(1),self.known(10)
        output,report=m.reorder_segment(chars,e,{},offset=15)
        self.assertEqual(report["participant_positions"],[17,19])
        self.assert_pool_contract(chars,e,output,report,offset=15)

    def test_participants_can_all_be_after_rank18(self):
        chars,e=self.prepare(40)
        e[chars[22]],e[chars[31]]=self.known(1),self.known(10)
        output,report=m.reorder_segment(chars,e,{})
        self.assertEqual(report["participant_positions"],[23,32])
        self.assert_pool_contract(chars,e,output,report)

    def test_mcbopomofo_cannot_override_official_frequency_order(self):
        chars,e=self.prepare(20)
        e[chars[1]],e[chars[10]],e[chars[19]]=self.known(.1),self.known(10),self.known(20)
        expected,_=m.reorder_segment(chars,e,{})
        actual,report=m.reorder_segment(chars,e,{chars[1]:100,chars[10]:50,chars[19]:-100})
        self.assertEqual(actual,expected)
        self.assert_pool_contract(chars,e,actual,report)

    def test_input_immutable_unselected_slots_unchanged_and_output_deterministic(self):
        chars,e=self.prepare(25)
        for index,freq in ((1,.1),(8,.2),(10,3),(19,10),(24,20)):
            e[chars[index]]=self.known(freq)
        before=copy.deepcopy((chars,e))
        output,report=m.reorder_segment(chars,e,{})
        self.assertEqual((chars,e),before)
        self.assertEqual((output,report),m.reorder_segment(chars,e,{}))
        self.assert_pool_contract(chars,e,output,report)


if __name__ == "__main__":
    unittest.main()
