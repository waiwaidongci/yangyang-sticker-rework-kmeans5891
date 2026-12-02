"""Business rules for paired wipe trials and new-wipe rollout orders."""
from src.database import pool
from src.domain import trial
from src.enums import RolloutState, TrialVerdict, WipeMethod
from src.errors import Problem
from src.models import audit, runs, trials as model
from src.schemas.trials import ReadingInput, RolloutIssueInput


def _run_records(run):
    if run is None:
        raise Problem(404, "run_missing", "Run was not found.")
    if run["state"] != "succeeded" or not run.get("report"):
        raise Problem(409, "run_not_complete", "Trials require a succeeded run.")
    return run["report"]["artifact"]["records"]


def create_trial(data, actor_id):
    with pool.connection() as conn:
        run = runs.retrieve(conn, data.run_id, lock=True)
        records = _run_records(run)
        if model.trial_by_run(conn, data.run_id) is not None:
            raise Problem(409, "trial_exists", "This run already has a paired trial; retries reuse it.")
        pairs, unpaired = trial.draw_pairs(records, data.draw_seed)
        if not pairs:
            raise Problem(422, "no_pairable_zones", "No board/profile group contains two microzones.")
        analysis = trial.analyze(pairs, {})
        name = data.name or f"paired-wipe-trial-{run['id'].hex[:8]}"
        item = model.create_trial(conn, data.run_id, name, data.draw_seed, pairs, unpaired, analysis, actor_id)
        audit.record(conn, actor_id, "trial.created", item["id"], {
            "run_id": str(data.run_id), "pairs": len(pairs), "unpaired": len(unpaired),
        })
    return item


def get_trial(trial_id):
    with pool.connection() as conn:
        item = model.retrieve(conn, trial_id)
    if item is None:
        raise Problem(404, "trial_missing", "Trial was not found.")
    return item


def list_trials(limit, offset):
    with pool.connection() as conn:
        return model.latest(conn, limit, offset)


def _locate_pair(trial_row, pair_no):
    for pair in trial_row["pairs"]:
        if pair["pair_no"] == pair_no:
            return pair
    raise Problem(404, "pair_missing", "Pair number does not exist in this trial.")


def _refresh_analysis(conn, trial_row):
    readings, _stored = model.current_readings(conn, trial_row["id"])
    analysis = trial.analyze(trial_row["pairs"], readings)
    model.save_analysis(conn, trial_row["id"], analysis)
    return analysis


def _reconcile_rollout(conn, trial_row, before, after, actor_id):
    """Late corrections that break dominance freeze started orders, stop unstarted ones."""
    lost = trial.dominance_lost(before, after)
    if not lost:
        return []
    affected = model.opened_orders(conn, trial_row["id"], lost)
    changes = []
    for order in affected:
        if order["state"] == RolloutState.STARTED:
            # Already wiped: finish the signed new-wipe order as planned.
            updated = model.update_order_state(
                conn, order["id"], RolloutState.NEW_FINISHED, wipe_method=WipeMethod.NEW, finished=True
            )
            changes.append({"order_id": str(order["id"]), "action": "finish_signed_new_wipe",
                            "state": updated["state"]})
        else:
            # Not yet wiped: the order is withdrawn and work returns to the legacy wipe.
            updated = model.update_order_state(
                conn, order["id"], RolloutState.CANCELLED, wipe_method=WipeMethod.LEGACY
            )
            changes.append({"order_id": str(order["id"]), "action": "withdraw_to_legacy",
                            "state": updated["state"]})
    audit.record(conn, actor_id, "trial.rollout_reconciled", trial_row["id"],
                 {"lost_profiles": lost, "orders": changes})
    return changes


def record_reading(trial_id, pair_no, side, data: ReadingInput, actor_id):
    with pool.connection() as conn:
        trial_row = model.retrieve(conn, trial_id, lock=True)
        if trial_row is None:
            raise Problem(404, "trial_missing", "Trial was not found.")
        pair = _locate_pair(trial_row, pair_no)
        if side not in trial.METHODS:
            raise Problem(422, "unknown_side", "Side must be 'legacy' or 'new'.")
        assigned = pair["assignment"][side]
        executed = data.executed_method.value if data.executed_method else side
        deviation = executed != side
        reading = data.model_dump(exclude_none=True)
        try:
            trial.reading_interval(reading)
        except ValueError as error:
            raise Problem(422, "invalid_reading", str(error)) from None

        is_correction = model.reading_exists(conn, trial_id, pair_no, side)
        before = trial_row["analysis"]
        model.upsert_reading(conn, trial_id, pair_no, side, reading, executed, deviation)
        model.record_event(conn, trial_id, pair_no, side, reading, side, executed, is_correction, actor_id)
        # A temporary method swap is traced on both stored sides for reporting,
        # while the grouping remains the original draw.
        if deviation:
            other = WipeMethod.NEW.value if side == WipeMethod.LEGACY.value else WipeMethod.LEGACY.value
            conn.execute(
                """UPDATE trial_pair_readings SET protocol_deviation=true
                WHERE trial_id=%s AND pair_no=%s AND side=%s""",
                (trial_id, pair_no, other),
            )
            model.mark_pair_deviation(conn, trial_id, pair_no)
        after = _refresh_analysis(conn, trial_row)
        changes = _reconcile_rollout(conn, trial_row, before, after, actor_id)
        audit.record(conn, actor_id, "trial.reading_recorded", trial_id, {
            "pair_no": pair_no, "side": side, "correction": is_correction,
            "protocol_deviation": deviation, "verdict": after["verdict"],
        })
        result = {
            "pair_no": pair_no, "side": side, "assigned_method": side,
            "executed_method": executed, "protocol_deviation": deviation,
            "is_correction": is_correction, "inserted": not is_correction,
            "reading": reading, "analysis": after,
            "rollout_changes": changes,
        }
    return result


def reading_history(trial_id):
    with pool.connection() as conn:
        trial_row = model.retrieve(conn, trial_id)
        if trial_row is None:
            raise Problem(404, "trial_missing", "Trial was not found.")
        return model.list_events(conn, trial_id)


def issue_rollout(trial_id, data: RolloutIssueInput, actor_id):
    with pool.connection() as conn:
        trial_row = model.retrieve(conn, trial_id, lock=True)
        if trial_row is None:
            raise Problem(404, "trial_missing", "Trial was not found.")
        analysis = trial_row["analysis"]
        profile = data.residue_profile
        if profile not in analysis["profiles"]:
            raise Problem(404, "profile_missing", "Residue profile is absent from this trial.")
        if analysis["verdict"] != TrialVerdict.NEW_DOMINANT or \
                analysis["profiles"][profile]["verdict"] != "new_dominant":
            raise Problem(409, "dominance_not_confirmed",
                          "Rollout requires the new wipe to dominate across the whole interval.")
        run = runs.retrieve(conn, trial_row["run_id"])
        records = run["report"]["artifact"]["records"]
        available = {zone["zone_id"]: zone for zone in
                     trial.rollout_zones(records, profile, trial_row["pairs"])}
        unknown = [zone_id for zone_id in data.zone_ids if zone_id not in available]
        if unknown:
            raise Problem(422, "unknown_zones", f"Zones do not belong to profile {profile}: {unknown[:5]}.")
        duplicates = len(data.zone_ids) != len(set(data.zone_ids))
        if duplicates:
            raise Problem(422, "duplicate_zones", "Each zone may receive only one rollout order.")
        existing = conn.execute(
            "SELECT zone_id FROM rollout_orders WHERE trial_id=%s AND zone_id = ANY(%s)",
            (trial_id, data.zone_ids),
        ).fetchall()
        if existing:
            raise Problem(409, "order_exists",
                          f"An order already exists for zone {existing[0]['zone_id']}.")
        zones = [available[zone_id] for zone_id in data.zone_ids]
        evidence = trial.evidence_snapshot(trial_row, analysis, profile)
        orders = model.issue_orders(conn, trial_id, zones, evidence, actor_id)
        audit.record(conn, actor_id, "rollout.issued", trial_id, {
            "profile": profile, "orders": [str(order["id"]) for order in orders],
        })
    return orders


def list_rollout(trial_id):
    with pool.connection() as conn:
        trial_row = model.retrieve(conn, trial_id)
        if trial_row is None:
            raise Problem(404, "trial_missing", "Trial was not found.")
        return model.list_orders(conn, trial_id)


def _load_order(conn, order_id):
    order = model.retrieve_order(conn, order_id, lock=True)
    if order is None:
        raise Problem(404, "order_missing", "Rollout order was not found.")
    return order


def start_order(order_id, actor_id):
    with pool.connection() as conn:
        order = _load_order(conn, order_id)
        if order["state"] != RolloutState.ISSUED:
            raise Problem(409, "order_not_issuable", f"Order in state {order['state']} cannot start.")
        updated = model.update_order_state(conn, order_id, RolloutState.STARTED, started=True)
        audit.record(conn, actor_id, "rollout.started", order_id, {"zone_id": order["zone_id"]})
    return updated


def finish_order(order_id, actor_id):
    """Finish on the wipe currently assigned; reconciled orders keep their frozen method."""
    with pool.connection() as conn:
        order = _load_order(conn, order_id)
        if order["state"] == RolloutState.STARTED:
            updated = model.update_order_state(
                conn, order_id, RolloutState.NEW_FINISHED, wipe_method=WipeMethod.NEW, finished=True
            )
        elif order["state"] == RolloutState.LEGACY_FINISHING:
            updated = model.update_order_state(
                conn, order_id, RolloutState.LEGACY_FINISHED, wipe_method=WipeMethod.LEGACY, finished=True
            )
        else:
            raise Problem(409, "order_not_open", f"Order in state {order['state']} cannot finish.")
        audit.record(conn, actor_id, "rollout.finished", order_id, {
            "zone_id": order["zone_id"], "wipe_method": updated["wipe_method"],
        })
    return updated


def switch_order_to_legacy(order_id, actor_id):
    """Manual fallback for an unstarted order when the floor team reverts to legacy."""
    with pool.connection() as conn:
        order = _load_order(conn, order_id)
        if order["state"] != RolloutState.ISSUED:
            raise Problem(409, "order_locked",
                          "Only unstarted orders can switch back to the legacy wipe.")
        updated = model.update_order_state(
            conn, order_id, RolloutState.LEGACY_FINISHING, wipe_method=WipeMethod.LEGACY
        )
        audit.record(conn, actor_id, "rollout.legacy_switch", order_id, {"zone_id": order["zone_id"]})
    return updated


def add_recheck(order_id, data, actor_id):
    """Rollout rechecks never re-enter the trial; they attach to the signed order only."""
    with pool.connection() as conn:
        order = _load_order(conn, order_id)
        if order["state"] not in (RolloutState.NEW_FINISHED, RolloutState.LEGACY_FINISHED):
            raise Problem(409, "order_not_finished", "Rechecks require a finished order.")
        row = model.add_recheck(conn, order_id, data.residue_area_pct, data.note, actor_id)
        audit.record(conn, actor_id, "rollout.recheck_recorded", order_id, {
            "residue_area_pct": data.residue_area_pct, "in_trial": False,
        })
    return row


def recheck_history(order_id):
    with pool.connection() as conn:
        order = model.retrieve_order(conn, order_id)
        if order is None:
            raise Problem(404, "order_missing", "Rollout order was not found.")
        rechecks = model.list_rechecks(conn, order_id)
    return {"order_id": order_id, "evidence": order["evidence"], "rechecks": rechecks}


def order_detail(order_id):
    with pool.connection() as conn:
        order = model.retrieve_order(conn, order_id)
        if order is None:
            raise Problem(404, "order_missing", "Rollout order was not found.")
        rechecks = model.list_rechecks(conn, order_id)
    return {**order, "rechecks": rechecks}
