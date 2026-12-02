from uuid import uuid4

from psycopg.types.json import Jsonb


TRIAL_SUMMARY = "id, run_id, name, draw_seed, pairs, unpaired_zone_ids, analysis, created_at"
ORDER_SUMMARY = (
    "id, trial_id, zone_id, board, position, residue_profile, state, wipe_method, "
    "evidence, started_at, finished_at, created_at"
)


def create_trial(conn, run_id, name, seed, pairs, unpaired, analysis, actor_id):
    return conn.execute(
        f"""INSERT INTO cleaning_trials
        (id, run_id, name, draw_seed, pairs, unpaired_zone_ids, analysis, created_by)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING {TRIAL_SUMMARY}""",
        (uuid4(), run_id, name, seed, Jsonb(pairs), Jsonb(unpaired), Jsonb(analysis), actor_id),
    ).fetchone()


def trial_by_run(conn, run_id, lock=False):
    clause = "FOR UPDATE" if lock else ""
    return conn.execute(
        f"SELECT * FROM cleaning_trials WHERE run_id=%s {clause}", (run_id,)
    ).fetchone()


def retrieve(conn, trial_id, lock=False):
    clause = "FOR UPDATE" if lock else ""
    return conn.execute(
        f"SELECT * FROM cleaning_trials WHERE id=%s {clause}", (trial_id,)
    ).fetchone()


def latest(conn, limit, offset):
    return conn.execute(
        f"SELECT {TRIAL_SUMMARY} FROM cleaning_trials "
        "ORDER BY created_at DESC, id DESC LIMIT %s OFFSET %s",
        (limit, offset),
    ).fetchall()


def save_analysis(conn, trial_id, analysis):
    conn.execute(
        "UPDATE cleaning_trials SET analysis=%s WHERE id=%s",
        (Jsonb(analysis), trial_id),
    )


def current_readings(conn, trial_id):
    rows = conn.execute(
        "SELECT pair_no, side, reading, executed_method, protocol_deviation "
        "FROM trial_pair_readings WHERE trial_id=%s ORDER BY pair_no, side",
        (trial_id,),
    ).fetchall()
    readings = {}
    for row in rows:
        readings.setdefault(row["pair_no"], {})[row["side"]] = row["reading"]
    return readings, rows


def reading_exists(conn, trial_id, pair_no, side):
    return conn.execute(
        "SELECT 1 FROM trial_pair_readings WHERE trial_id=%s AND pair_no=%s AND side=%s",
        (trial_id, pair_no, side),
    ).fetchone() is not None


def upsert_reading(conn, trial_id, pair_no, side, reading, executed_method, deviation):
    conn.execute(
        """INSERT INTO trial_pair_readings
        (trial_id, pair_no, side, reading, executed_method, protocol_deviation)
        VALUES (%s,%s,%s,%s,%s,%s)
        ON CONFLICT (trial_id, pair_no, side) DO UPDATE
        SET reading=EXCLUDED.reading, executed_method=EXCLUDED.executed_method,
            protocol_deviation=EXCLUDED.protocol_deviation, updated_at=now()""",
        (trial_id, pair_no, side, Jsonb(reading), executed_method, deviation),
    )


def mark_pair_deviation(conn, trial_id, pair_no):
    """Persist a temporary method swap on the drawn pair itself, keeping pair order."""
    conn.execute(
        """UPDATE cleaning_trials SET pairs = (
            SELECT jsonb_agg(
                CASE WHEN (elem->>'pair_no')::int = %s
                     THEN elem || '{"protocol_deviation": true}'::jsonb
                     ELSE elem END
                ORDER BY ordinality
            )
            FROM jsonb_array_elements(pairs) WITH ORDINALITY AS t(elem, ordinality)
        ) WHERE id=%s""",
        (pair_no, trial_id),
    )


def record_event(conn, trial_id, pair_no, side, reading, assigned, executed, correction, actor_id):
    conn.execute(
        """INSERT INTO trial_reading_events
        (trial_id, pair_no, side, reading, assigned_method, executed_method, is_correction, actor_id)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
        (trial_id, pair_no, side, Jsonb(reading), assigned, executed, correction, actor_id),
    )


def list_events(conn, trial_id):
    return conn.execute(
        """SELECT e.id, e.pair_no, e.side, e.reading, e.assigned_method, e.executed_method,
        e.is_correction, e.created_at, u.username AS actor
        FROM trial_reading_events e LEFT JOIN users u ON u.id=e.actor_id
        WHERE e.trial_id=%s ORDER BY e.id""",
        (trial_id,),
    ).fetchall()


def issue_orders(conn, trial_id, zones, evidence, actor_id):
    created = []
    for zone in zones:
        row = conn.execute(
            f"""INSERT INTO rollout_orders
            (id, trial_id, zone_id, board, position, residue_profile, state, wipe_method, evidence, issued_by)
            VALUES (%s,%s,%s,%s,%s,%s,'issued','new',%s,%s) RETURNING {ORDER_SUMMARY}""",
            (uuid4(), trial_id, zone["zone_id"], zone["board"], zone["position"],
             zone["residue_profile"], Jsonb(evidence), actor_id),
        ).fetchone()
        created.append(row)
    return created


def retrieve_order(conn, order_id, lock=False):
    clause = "FOR UPDATE" if lock else ""
    return conn.execute(
        f"SELECT * FROM rollout_orders WHERE id=%s {clause}", (order_id,)
    ).fetchone()


def list_orders(conn, trial_id):
    return conn.execute(
        f"SELECT {ORDER_SUMMARY} FROM rollout_orders WHERE trial_id=%s "
        "ORDER BY residue_profile, board, position, zone_id",
        (trial_id,),
    ).fetchall()


def opened_orders(conn, trial_id, profiles):
    return conn.execute(
        f"""SELECT {ORDER_SUMMARY} FROM rollout_orders
        WHERE trial_id=%s AND residue_profile = ANY(%s) AND state IN ('issued','started')
        ORDER BY board, position, zone_id""",
        (trial_id, profiles),
    ).fetchall()


def update_order_state(conn, order_id, state, wipe_method=None, started=False, finished=False):
    sets = ["state=%s"]
    args = [state]
    if wipe_method is not None:
        sets.append("wipe_method=%s")
        args.append(wipe_method)
    if started:
        sets.append("started_at=now()")
    if finished:
        sets.append("finished_at=now()")
    args.append(order_id)
    return conn.execute(
        f"UPDATE rollout_orders SET {', '.join(sets)} WHERE id=%s RETURNING {ORDER_SUMMARY}",
        tuple(args),
    ).fetchone()


def add_recheck(conn, order_id, reading, note, actor_id):
    row = conn.execute(
        """INSERT INTO rollout_rechecks (order_id, residue_area_pct, note, actor_id)
        VALUES (%s,%s,%s,%s) RETURNING id, order_id, residue_area_pct, note, created_at""",
        (order_id, reading, note, actor_id),
    ).fetchone()
    return row


def list_rechecks(conn, order_id):
    return conn.execute(
        """SELECT r.id, r.order_id, r.residue_area_pct, r.note, r.created_at, u.username AS actor
        FROM rollout_rechecks r LEFT JOIN users u ON u.id=r.actor_id
        WHERE r.order_id=%s ORDER BY r.id""",
        (order_id,),
    ).fetchall()
