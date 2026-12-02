"""Paired trial comparing the legacy wipe against the new wipe.

Microzones from one board and one residue profile are drawn into pairs.
Each pair keeps its draw forever: retries reuse the stored pairing and never
draw again. Residue coverage after wiping is the effect metric; a smaller
value is better. A missed reading is entered as the range the meter could
have produced, so every reported difference stays an interval.
"""
from collections import defaultdict
from random import Random

from src.enums import PairVerdict, ProfileVerdict, TrialVerdict, WipeMethod


METHODS = (WipeMethod.LEGACY.value, WipeMethod.NEW.value)
# One draw bit per pair; the same seed reproduces every assignment.
DEFAULT_SEED = 41291


def _method(rng):
    return WipeMethod.NEW.value if rng.getrandbits(1) else WipeMethod.LEGACY.value


def draw_pairs(records, seed=DEFAULT_SEED):
    """Pair microzones within each (board, residue_profile) group.

    Groups and members are ordered by stable identifiers so the draw only
    depends on the stored seed and is identical when the input is reordered.
    An odd leftover microzone stays unpaired and never enters the trial.
    """
    groups = defaultdict(list)
    for row in records:
        groups[(row["board"], row["residue_profile"])].append(row)
    rng = Random(seed)
    pairs, unpaired = [], []
    for key in sorted(groups):
        members = sorted(groups[key], key=lambda row: (row["position"], row["id"]))
        board, profile = key
        for first, second in zip(members[::2], members[1::2]):
            chosen = _method(rng)
            assignment = {
                WipeMethod.LEGACY.value: first["id"] if chosen == WipeMethod.LEGACY else second["id"],
                WipeMethod.NEW.value: second["id"] if chosen == WipeMethod.LEGACY else first["id"],
            }
            pairs.append({
                "pair_no": len(pairs) + 1,
                "board": board,
                "residue_profile": profile,
                "zone_ids": [first["id"], second["id"]],
                "assignment": assignment,
            })
        if len(members) % 2:
            unpaired.append(members[-1]["id"])
    return pairs, sorted(unpaired)


def reading_interval(reading):
    """Normalize one side reading to a closed [low, high] coverage interval."""
    mode = reading["mode"]
    if mode == "exact":
        value = float(reading["coverage_pct"])
        return value, value
    if mode == "range":
        low, high = float(reading["coverage_low_pct"]), float(reading["coverage_high_pct"])
        if low > high:
            raise ValueError("coverage_low_pct must not exceed coverage_high_pct.")
        return low, high
    # Missed reading: keep the full range the meter could plausibly return.
    bounds = reading.get("possible")
    if bounds is None:
        bounds = {"low": 0.0, "high": 100.0}
    low, high = float(bounds["low"]), float(bounds["high"])
    if not (0.0 <= low <= high <= 100.0):
        raise ValueError("Possible readings must stay inside 0-100 coverage.")
    return low, high


def pair_difference(legacy_reading, new_reading):
    """Return legacy-minus-new coverage as an interval and per-pair verdict.

    Positive values favor the new wipe. The interval stays undetermined until
    a reading makes its sign certain.
    """
    legacy_low, legacy_high = reading_interval(legacy_reading)
    new_low, new_high = reading_interval(new_reading)
    low = legacy_low - new_high
    high = legacy_high - new_low
    if low > 0:
        verdict = PairVerdict.NEW_DOMINANT.value
    elif high < 0:
        verdict = "legacy_dominant"
    else:
        verdict = PairVerdict.MIXED.value
    return {
        "difference_low_pct": round(low, 6),
        "difference_high_pct": round(high, 6),
        "verdict": verdict,
    }


def analyze(pairs, current_readings):
    """Recompute every pair interval and aggregate per residue profile."""
    pair_results = []
    profile_buckets = defaultdict(list)
    for pair in pairs:
        readings = current_readings.get(pair["pair_no"], {})
        legacy = readings.get(WipeMethod.LEGACY.value)
        new = readings.get(WipeMethod.NEW.value)
        if legacy is None or new is None:
            result = {
                "pair_no": pair["pair_no"], "board": pair["board"],
                "residue_profile": pair["residue_profile"], "zone_ids": pair["zone_ids"],
                "assignment": pair["assignment"], "complete": False,
                "difference_low_pct": None, "difference_high_pct": None,
                "verdict": PairVerdict.UNDETERMINED.value,
                "protocol_deviation": pair.get("protocol_deviation", False),
            }
        else:
            difference = pair_difference(legacy, new)
            result = {
                "pair_no": pair["pair_no"], "board": pair["board"],
                "residue_profile": pair["residue_profile"], "zone_ids": pair["zone_ids"],
                "assignment": pair["assignment"], "complete": True,
                "difference_low_pct": difference["difference_low_pct"],
                "difference_high_pct": difference["difference_high_pct"],
                "verdict": difference["verdict"],
                "protocol_deviation": pair.get("protocol_deviation", False),
            }
        pair_results.append(result)
        profile_buckets[pair["residue_profile"]].append(result)

    profiles = {}
    for profile in sorted(profile_buckets):
        rows = profile_buckets[profile]
        complete = [row for row in rows if row["complete"]]
        if not complete:
            verdict = ProfileVerdict.NO_COMPLETE_PAIRS.value
            diff_low = diff_high = None
        else:
            diff_low = round(sum(row["difference_low_pct"] for row in complete), 6)
            diff_high = round(sum(row["difference_high_pct"] for row in complete), 6)
            # The new wipe must win across the whole propagated interval of
            # every completed pair, not merely on the aggregate average.
            all_pairs_positive = all(
                row["difference_low_pct"] > 0 for row in complete
            )
            if diff_low > 0 and all_pairs_positive:
                verdict = ProfileVerdict.NEW_DOMINANT.value
            else:
                verdict = ProfileVerdict.NOT_CONFIRMED.value
        profiles[profile] = {
            "residue_profile": profile,
            "pair_count": len(rows),
            "complete_pair_count": len(complete),
            "undetermined_pair_count": sum(
                1 for row in complete if row["verdict"] != PairVerdict.NEW_DOMINANT.value
            ),
            "difference_low_pct": diff_low,
            "difference_high_pct": diff_high,
            "verdict": verdict,
            "deviation_pair_count": sum(1 for row in rows if row["protocol_deviation"]),
        }

    dominant = [name for name, summary in profiles.items()
                if summary["verdict"] == ProfileVerdict.NEW_DOMINANT.value]
    if not profiles or all(summary["verdict"] == ProfileVerdict.NO_COMPLETE_PAIRS.value
                           for summary in profiles.values()):
        overall = TrialVerdict.PENDING.value
    elif len(dominant) == len(profiles):
        overall = TrialVerdict.NEW_DOMINANT.value
    else:
        overall = TrialVerdict.NOT_CONFIRMED.value
    return {
        "pair_results": pair_results,
        "profiles": profiles,
        "dominant_profiles": dominant,
        "verdict": overall,
    }


def dominance_lost(before, after):
    """Profiles whose new-wipe dominance cannot be confirmed after correction."""
    before_set = set(before.get("dominant_profiles", ()))
    after_set = set(after.get("dominant_profiles", ()))
    return sorted(before_set - after_set)


def zone_pair_index(pairs):
    index = {}
    for pair in pairs:
        for zone_id in pair["zone_ids"]:
            index[zone_id] = pair["pair_no"]
    return index


def rollout_zones(records, residue_profile, pairs):
    """All microzones carrying the profile, paired zones flagged for tracing."""
    paired = set(zone_pair_index(pairs))
    return [
        {
            "zone_id": row["id"], "board": row["board"], "position": row["position"],
            "residue_profile": row["residue_profile"],
            "in_trial": row["id"] in paired,
        }
        for row in sorted(records, key=lambda row: (row["board"], row["position"], row["id"]))
        if row["residue_profile"] == residue_profile
    ]


def evidence_snapshot(trial, analysis, residue_profile):
    """Immutable evidence fixed when a rollout order is signed."""
    summary = analysis["profiles"][residue_profile]
    pairs = [
        {
            "pair_no": row["pair_no"], "board": row["board"],
            "residue_profile": row["residue_profile"], "zone_ids": row["zone_ids"],
            "assignment": row["assignment"], "complete": row["complete"],
            "difference_low_pct": row["difference_low_pct"],
            "difference_high_pct": row["difference_high_pct"],
            "verdict": row["verdict"], "protocol_deviation": row["protocol_deviation"],
        }
        for row in analysis["pair_results"] if row["residue_profile"] == residue_profile
    ]
    return {
        "trial_verdict_at_issue": analysis["verdict"],
        "profile_verdict_at_issue": summary["verdict"],
        "profile_summary": summary,
        "pairs": pairs,
        "draw_seed": trial["draw_seed"],
    }
