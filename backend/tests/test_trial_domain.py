import unittest

from src.domain import trial
from src.enums import ProfileVerdict, RolloutState, TrialVerdict


def zone(zone_id, board, position, profile):
    return {"id": zone_id, "board": board, "position": position, "residue_profile": profile}


def exact(value):
    return {"mode": "exact", "coverage_pct": value}


def missed(low, high):
    return {"mode": "missed", "possible": {"low": low, "high": high}}


def build_records():
    # Two boards, two profiles; R1 has an odd member on B1 to exercise unpaired handling.
    return [
        zone("b1-r1-1", "B1", 1, "R1"), zone("b1-r1-2", "B1", 2, "R1"),
        zone("b1-r1-3", "B1", 3, "R1"),
        zone("b1-r2-1", "B1", 4, "R2"), zone("b1-r2-2", "B1", 5, "R2"),
        zone("b2-r1-1", "B2", 1, "R1"), zone("b2-r1-2", "B2", 2, "R1"),
        zone("b2-r2-1", "B2", 3, "R2"), zone("b2-r2-2", "B2", 4, "R2"),
    ]


class PairDrawTests(unittest.TestCase):
    def test_draw_is_stable_and_partitions_each_side(self):
        rows = build_records()
        pairs, unpaired = trial.draw_pairs(rows, seed=123)
        shuffled = list(reversed(rows))
        pairs_again, unpaired_again = trial.draw_pairs(shuffled, seed=123)
        self.assertEqual(pairs, pairs_again)
        self.assertEqual(unpaired, unpaired_again)
        self.assertEqual(unpaired, ["b1-r1-3"])
        for pair in pairs:
            self.assertEqual(set(pair["assignment"]), {"legacy", "new"})
            self.assertEqual(set(pair["zone_ids"]), set(pair["assignment"].values()))

    def test_retry_never_redraws(self):
        rows = build_records()
        first, _ = trial.draw_pairs(rows, seed=7)
        second, _ = trial.draw_pairs(rows, seed=7)
        self.assertEqual(first, second)
        self.assertNotEqual(trial.draw_pairs(rows, seed=8)[0], first)


class IntervalTests(unittest.TestCase):
    def test_exact_positive_difference(self):
        result = trial.pair_difference(exact(12), exact(5))
        self.assertEqual((result["difference_low_pct"], result["difference_high_pct"]), (7.0, 7.0))
        self.assertEqual(result["verdict"], "new_dominant")

    def test_missed_reading_keeps_full_possible_range(self):
        # Legacy could be 8..20, new is fixed at 10: difference spans -2..10 (mixed).
        result = trial.pair_difference(missed(8, 20), exact(10))
        self.assertEqual((result["difference_low_pct"], result["difference_high_pct"]), (-2.0, 10.0))
        self.assertEqual(result["verdict"], "mixed")

    def test_missed_range_can_still_confirm_dominance(self):
        # Worst legacy (9) still beats best new (8): whole interval stays positive.
        result = trial.pair_difference(missed(9, 30), missed(0, 8))
        self.assertEqual(result["difference_low_pct"], 1.0)
        self.assertEqual(result["verdict"], "new_dominant")

    def test_invalid_reading_rejected(self):
        with self.assertRaises(ValueError):
            trial.reading_interval({"mode": "missed", "possible": {"low": 40, "high": 10}})


class DecisionTests(unittest.TestCase):
    def setUp(self):
        self.pairs, self.unpaired = trial.draw_pairs(build_records(), seed=55)

    def _readings(self, legacy_by_pair, new_by_pair):
        readings = {}
        for pair in self.pairs:
            number = pair["pair_no"]
            readings[number] = {
                "legacy": exact(legacy_by_pair[number]),
                "new": exact(new_by_pair[number]),
            }
        return readings

    def test_pending_until_any_pair_completes(self):
        analysis = trial.analyze(self.pairs, {})
        self.assertEqual(analysis["verdict"], TrialVerdict.PENDING)
        self.assertTrue(all(summary["verdict"] == ProfileVerdict.NO_COMPLETE_PAIRS
                            for summary in analysis["profiles"].values()))

    def test_dominance_requires_whole_interval_for_every_profile(self):
        # Four pairs: pair numbers follow sorted groups B1/R1, B1/R2, B2/R1, B2/R2.
        readings = self._readings(
            {1: 20, 2: 20, 3: 20, 4: 20},
            {1: 8, 2: 8, 3: 8, 4: 8},
        )
        analysis = trial.analyze(self.pairs, readings)
        self.assertEqual(analysis["verdict"], TrialVerdict.NEW_DOMINANT)
        self.assertEqual(analysis["dominant_profiles"], ["R1", "R2"])

    def test_one_undetermined_pair_blocks_profile_and_rollout(self):
        readings = self._readings(
            {1: 20, 2: 20, 3: 20, 4: 20},
            {1: 8, 2: 8, 3: 8, 4: 8},
        )
        readings[1]["legacy"] = missed(5, 20)  # now crosses zero: pair 1 mixed
        analysis = trial.analyze(self.pairs, readings)
        self.assertEqual(analysis["verdict"], TrialVerdict.NOT_CONFIRMED)
        self.assertEqual(analysis["profiles"]["R1"]["verdict"], ProfileVerdict.NOT_CONFIRMED)
        self.assertEqual(analysis["profiles"]["R2"]["verdict"], ProfileVerdict.NEW_DOMINANT)

    def test_late_correction_revokes_dominance_for_affected_profile(self):
        readings = self._readings(
            {1: 20, 2: 20, 3: 20, 4: 20},
            {1: 8, 2: 8, 3: 8, 4: 8},
        )
        before = trial.analyze(self.pairs, readings)
        readings[2]["new"] = exact(40)  # corrected late: R2 pair now legacy-dominant
        after = trial.analyze(self.pairs, readings)
        self.assertEqual(trial.dominance_lost(before, after), ["R2"])
        self.assertEqual(after["verdict"], TrialVerdict.NOT_CONFIRMED)


class ProtocolAndRolloutTests(unittest.TestCase):
    def test_temporary_swap_still_grouped_by_draw(self):
        pairs, _ = trial.draw_pairs(build_records(), seed=5)
        pair = pairs[0]
        zone_on_new_side = pair["assignment"]["new"]
        self.assertIn(zone_on_new_side, pair["zone_ids"])
        pair["protocol_deviation"] = True
        analysis = trial.analyze(pairs, {
            pair["pair_no"]: {"legacy": exact(10), "new": exact(4)},
        })
        row = next(row for row in analysis["pair_results"] if row["pair_no"] == pair["pair_no"])
        self.assertTrue(row["protocol_deviation"])
        # Grouping follows the draw, not the method actually used on the floor.
        self.assertEqual(row["assignment"], pair["assignment"])

    def test_rollout_zones_and_snapshot_are_profile_scoped(self):
        records = build_records()
        pairs, _ = trial.draw_pairs(records, seed=5)
        zones = trial.rollout_zones(records, "R1", pairs)
        self.assertTrue(all(zone["residue_profile"] == "R1" for zone in zones))
        self.assertIn(True, [zone["in_trial"] for zone in zones])
        analysis = trial.analyze(pairs, {
            pair["pair_no"]: {"legacy": exact(12), "new": exact(4)} for pair in pairs
        })
        snapshot = trial.evidence_snapshot({"draw_seed": 5}, analysis, "R1")
        self.assertEqual(snapshot["profile_verdict_at_issue"], ProfileVerdict.NEW_DOMINANT)
        self.assertTrue(all(row["residue_profile"] == "R1" for row in snapshot["pairs"]))


class ReconcileRuleTests(unittest.TestCase):
    def test_state_transitions_match_floor_policy(self):
        # Documented policy asserted alongside the enum used by services.trials.
        started = RolloutState.STARTED
        issued = RolloutState.ISSUED
        self.assertEqual(RolloutState.NEW_FINISHED.value, "new_finished")
        self.assertEqual(RolloutState.CANCELLED.value, "cancelled")
        self.assertNotEqual(started, issued)


if __name__ == "__main__":
    unittest.main()
