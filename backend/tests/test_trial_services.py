import unittest
import unittest.mock
from uuid import uuid4

from psycopg.types.json import Jsonb

from src.database import pool
from src.enums import RolloutState, TrialVerdict, WipeMethod
from src.errors import Problem
from src.schemas.trials import (
    ReadingInput,
    RolloutIssueInput,
    RolloutRecheckInput,
    TrialCreate,
)
from src.services import trials


def _j(value):
    """Real psycopg reads Jsonb columns back as plain Python values."""
    return value.obj if isinstance(value, Jsonb) else value


class FakeConn:
    """Minimal stand-in for a psycopg connection backed by in-memory tables."""

    def __init__(self, state):
        self.state = state

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, args=()):
        return self.state.dispatch(sql, args)


class FakeResult:
    def __init__(self, rows=None, row=None):
        self._rows = rows if rows is not None else ([row] if row is not None else [])

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return self._rows


class FakeStore:
    def __init__(self, run):
        self.runs = {run["id"]: run}
        self.trials = {}
        self.readings = {}
        self.events = []
        self.orders = {}
        self.rechecks = []
        self.audit = []
        self.recheck_seq = 0

    def connection(self):
        return FakeConn(self)

    def dispatch(self, sql, args):
        s = " ".join(sql.split())
        if s.startswith("SELECT * FROM runs WHERE id=%s FOR UPDATE") or \
                s.startswith("SELECT * FROM runs WHERE id=%s"):
            return FakeResult(row=self.runs.get(args[0]))
        if s.startswith("INSERT INTO rollout_orders"):
            row = {
                "id": args[0], "trial_id": args[1], "zone_id": args[2], "board": args[3],
                "position": args[4], "residue_profile": args[5], "state": "issued",
                "wipe_method": "new", "evidence": _j(args[6]), "started_at": None,
                "finished_at": None, "created_at": "t0",
            }
            self.orders[args[0]] = row
            return FakeResult(row=row)
        if s.startswith("INSERT INTO rollout_rechecks"):
            self.recheck_seq += 1
            row = {"id": self.recheck_seq, "order_id": args[0],
                   "residue_area_pct": args[1], "note": args[2], "created_at": "t3"}
            self.rechecks.append(row)
            return FakeResult(row=row)
        if s.startswith("INSERT INTO cleaning_trials"):
            trial_id = args[0]
            row = {
                "id": trial_id, "run_id": args[1], "name": args[2], "draw_seed": args[3],
                "pairs": _j(args[4]), "unpaired_zone_ids": _j(args[5]), "analysis": _j(args[6]),
                "created_at": "t0",
            }
            self.trials[trial_id] = row
            return FakeResult(row=row)
        if s.startswith("SELECT * FROM cleaning_trials WHERE run_id=%s"):
            return FakeResult(row=next((t for t in self.trials.values() if t["run_id"] == args[0]), None))
        if s.startswith("SELECT * FROM cleaning_trials WHERE id=%s FOR UPDATE") or \
                s.startswith("SELECT * FROM cleaning_trials WHERE id=%s"):
            return FakeResult(row=self.trials.get(args[0]))
        if s.startswith("UPDATE cleaning_trials SET analysis=%s"):
            self.trials[args[1]]["analysis"] = _j(args[0])
            return FakeResult()
        if s.startswith("UPDATE cleaning_trials SET pairs ="):
            pair_no = args[0]
            for pair in self.trials[args[1]]["pairs"]:
                if pair["pair_no"] == pair_no:
                    pair["protocol_deviation"] = True
            return FakeResult()
        if s.startswith("SELECT 1 FROM trial_pair_readings"):
            return FakeResult(row=object() if (args[0], args[1], args[2]) in self.readings else None)
        if s.startswith("SELECT pair_no, side, reading, executed_method, protocol_deviation"):
            rows = [
                {"pair_no": key[1], "side": key[2], "reading": value["reading"],
                 "executed_method": value["executed_method"],
                 "protocol_deviation": value["deviation"]}
                for key, value in self.readings.items() if key[0] == args[0]
            ]
            return FakeResult(rows=rows)
        if s.startswith("INSERT INTO trial_pair_readings"):
            self.readings[(args[0], args[1], args[2])] = {
                "reading": _j(args[3]), "executed_method": args[4], "deviation": args[5],
            }
            return FakeResult()
        if s.startswith("UPDATE trial_pair_readings SET protocol_deviation=true"):
            return FakeResult()
        if s.startswith("INSERT INTO trial_reading_events"):
            self.events.append({"args": args})
            return FakeResult()
        if s.startswith("SELECT e.id"):
            return FakeResult(rows=list(self.events))
        if s.startswith("SELECT zone_id FROM rollout_orders"):
            trial_id, zone_ids = args
            rows = [{"zone_id": o["zone_id"]} for o in self.orders.values()
                    if o["trial_id"] == trial_id and o["zone_id"] in zone_ids]
            return FakeResult(rows=rows)
        if s.startswith("SELECT * FROM rollout_orders WHERE id=%s FOR UPDATE") or \
                s.startswith("SELECT * FROM rollout_orders WHERE id=%s"):
            return FakeResult(row=self.orders.get(args[0]))
        if "FROM rollout_orders WHERE trial_id=%s AND residue_profile = ANY(%s)" in s:
            trial_id, profiles = args
            rows = [o for o in self.orders.values()
                    if o["trial_id"] == trial_id and o["residue_profile"] in profiles
                    and o["state"] in ("issued", "started")]
            return FakeResult(rows=rows)
        if s.startswith("UPDATE rollout_orders SET"):
            order = self.orders[args[-1]]
            index = 0
            order["state"] = args[index]
            index += 1
            if "wipe_method=%s" in s:
                order["wipe_method"] = args[index]
                index += 1
            if "started_at=now()" in s:
                order["started_at"] = "t1"
            if "finished_at=now()" in s:
                order["finished_at"] = "t2"
            return FakeResult(row=order)
        if s.startswith("SELECT r.id"):
            rows = [r for r in self.rechecks if r["order_id"] == args[0]]
            return FakeResult(rows=rows)
        if s.startswith("INSERT INTO audit_events"):
            self.audit.append({"action": args[1], "resource": args[2], "details": args[3]})
            return FakeResult()
        raise AssertionError(f"Unhandled SQL in fake store: {s[:60]}")


def make_run():
    records = []
    # Board B1: R1 four zones (two pairs), R2 two zones (one pair).
    for i in range(1, 5):
        records.append({"id": f"b1-r1-{i}", "board": "B1", "position": i, "residue_profile": "R1"})
    for i in range(5, 7):
        records.append({"id": f"b1-r2-{i}", "board": "B1", "position": i, "residue_profile": "R2"})
    return {
        "id": uuid4(), "state": "succeeded", "dataset_id": uuid4(),
        "report": {"artifact": {"records": records}},
    }


def exact(value):
    return ReadingInput(mode="exact", coverage_pct=value)


class TrialServiceTests(unittest.TestCase):
    def setUp(self):
        self.run = make_run()
        self.store = FakeStore(self.run)
        self.actor = uuid4()
        self._patches = [
            unittest.mock.patch.object(pool, "connection", self.store.connection),
        ]
        for patched in self._patches:
            patched.start()

    def tearDown(self):
        for patched in self._patches:
            patched.stop()

    def _create_trial(self):
        return trials.create_trial(TrialCreate(run_id=self.run["id"]), self.actor)

    def _fill(self, trial_row, legacy, new):
        for pair in trial_row["pairs"]:
            trials.record_reading(trial_row["id"], pair["pair_no"], WipeMethod.LEGACY.value,
                                  exact(legacy), self.actor)
            trials.record_reading(trial_row["id"], pair["pair_no"], WipeMethod.NEW.value,
                                  exact(new), self.actor)

    def test_create_trial_draws_pairs_and_starts_pending(self):
        item = self._create_trial()
        self.assertEqual(item["analysis"]["verdict"], TrialVerdict.PENDING)
        self.assertEqual(len(item["pairs"]), 3)
        with self.assertRaises(Problem) as ctx:
            self._create_trial()
        self.assertEqual(ctx.exception.code, "trial_exists")

    def test_dominant_trial_allows_profile_rollout_with_frozen_evidence(self):
        item = self._create_trial()
        self._fill(item, 20, 6)
        refreshed = self.store.trials[item["id"]]
        self.assertEqual(refreshed["analysis"]["verdict"], TrialVerdict.NEW_DOMINANT)
        orders = trials.issue_rollout(
            item["id"], RolloutIssueInput(residue_profile="R1", zone_ids=["b1-r1-1", "b1-r1-2"]),
            self.actor,
        )
        self.assertEqual(len(orders), 2)
        self.assertTrue(all(o["state"] == RolloutState.ISSUED and o["wipe_method"] == WipeMethod.NEW
                            for o in orders))
        evidence = orders[0]["evidence"]
        self.assertEqual(evidence["profile_verdict_at_issue"], "new_dominant")
        self.assertTrue(evidence["pairs"])

    def test_rollout_blocked_without_dominance(self):
        item = self._create_trial()
        # Only one pair filled: trial stays pending.
        first = item["pairs"][0]
        trials.record_reading(item["id"], first["pair_no"], WipeMethod.LEGACY.value, exact(20), self.actor)
        trials.record_reading(item["id"], first["pair_no"], WipeMethod.NEW.value, exact(6), self.actor)
        with self.assertRaises(Problem) as ctx:
            trials.issue_rollout(
                item["id"], RolloutIssueInput(residue_profile="R1", zone_ids=["b1-r1-1"]), self.actor,
            )
        self.assertEqual(ctx.exception.code, "dominance_not_confirmed")

    def test_late_correction_finishes_started_and_withdraws_unstarted(self):
        item = self._create_trial()
        self._fill(item, 20, 6)
        orders = trials.issue_rollout(
            item["id"], RolloutIssueInput(residue_profile="R1", zone_ids=["b1-r1-1", "b1-r1-2"]),
            self.actor,
        )
        started_id, issued_id = orders[0]["id"], orders[1]["id"]
        trials.start_order(started_id, self.actor)

        # A late corrected reading on the first R1 pair breaks the positive interval.
        r1_pair = next(p for p in item["pairs"] if p["residue_profile"] == "R1")
        result = trials.record_reading(
            item["id"], r1_pair["pair_no"], WipeMethod.NEW.value, exact(40), self.actor,
        )
        self.assertTrue(result["is_correction"])
        actions = {c["order_id"]: c["action"] for c in result["rollout_changes"]}
        self.assertEqual(actions[str(started_id)], "finish_signed_new_wipe")
        self.assertEqual(actions[str(issued_id)], "withdraw_to_legacy")
        self.assertEqual(self.store.orders[started_id]["state"], RolloutState.NEW_FINISHED)
        self.assertEqual(self.store.orders[issued_id]["state"], RolloutState.CANCELLED)
        self.assertEqual(self.store.orders[issued_id]["wipe_method"], WipeMethod.LEGACY)

    def test_rechecks_attach_to_order_and_keep_issue_evidence_readable(self):
        item = self._create_trial()
        self._fill(item, 20, 6)
        order = trials.issue_rollout(
            item["id"], RolloutIssueInput(residue_profile="R2", zone_ids=["b1-r2-5"]), self.actor,
        )[0]
        trials.start_order(order["id"], self.actor)
        trials.finish_order(order["id"], self.actor)
        recheck = trials.add_recheck(
            order["id"], RolloutRecheckInput(residue_area_pct=2.5, note="post-rollout readback"),
            self.actor,
        )
        self.assertEqual(recheck["residue_area_pct"], 2.5)
        history = trials.recheck_history(order["id"])
        self.assertEqual(len(history["rechecks"]), 1)
        self.assertIn("pairs", history["evidence"])  # evidence fixed at issue time stays readable

    def test_temporary_swap_records_deviation_but_keeps_draw_grouping(self):
        item = self._create_trial()
        pair = item["pairs"][0]
        swapped = ReadingInput(mode="exact", coverage_pct=7, executed_method=WipeMethod.LEGACY)
        result = trials.record_reading(
            item["id"], pair["pair_no"], WipeMethod.NEW.value, swapped, self.actor,
        )
        self.assertTrue(result["protocol_deviation"])
        stored = self.store.trials[item["id"]]["pairs"][0]
        self.assertTrue(stored["protocol_deviation"])
        self.assertEqual(set(stored["assignment"]), {"legacy", "new"})


if __name__ == "__main__":
    unittest.main()
