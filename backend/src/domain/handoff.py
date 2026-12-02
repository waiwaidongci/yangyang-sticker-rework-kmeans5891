"""Allocate microzone rework by residue profile and distribute it across boards."""
from collections import Counter


def plan(records, capacity):
    candidates = [
        row for row in records
        if row["review"] or row["residue_area_pct"] >= 20 or row["cloth_drag_n"] >= 0.9
    ]
    profile_slots = Counter()
    board_slots = Counter()
    items = []
    while candidates and len(items) < capacity:
        index = min(range(len(candidates)), key=lambda i: (
            profile_slots[candidates[i]["residue_profile"]],
            board_slots[candidates[i]["board"]],
            not candidates[i]["review"],
            -candidates[i]["residue_area_pct"],
            -candidates[i]["cloth_drag_n"],
            candidates[i]["id"],
        ))
        row = candidates.pop(index)
        profile_slots[row["residue_profile"]] += 1
        board_slots[row["board"]] += 1
        items.append({
            "id": row["id"], "board": row["board"], "position": row["position"],
            "residue_profile": row["residue_profile"],
            "task": "check_residue_by_hand" if row["review"] else "wipe_and_verify_zone",
        })
    return {
        "items": items, "capacity_unit": "microzone_work_slots",
        "allocated_by_residue_profile": dict(sorted(profile_slots.items())),
        "boards_served": len(board_slots), "eligible_microzones": len(candidates) + len(items),
        "waiting_microzones": len(candidates),
    }
