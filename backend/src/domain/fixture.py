"""Seed 180 measurements from hand-held inspections of reusable boards."""
import numpy as np


CENTERS = ((8, 8, 0.45), (24, 42, 0.91), (61, 16, 2.1))


def sample_rows():
    rng = np.random.default_rng(9551)
    rows = []
    for i in range(180):
        center = CENTERS[(i // 9 + i) % len(CENTERS)]
        readings = rng.normal(center, (2.0, 2.1, 0.10))
        if i % 29 == 12:
            readings = rng.normal((41, 24, 1.35), (2.2, 2.1, 0.08))
        area, spots, drag = map(float, readings)
        rows.append({
            "id": f"qx-micro-{i + 1:03d}", "board": f"QX-{i % 9 + 1:02d}", "position": i // 9 + 1,
            "residue_area_pct": round(area, 3), "speck_count": int(round(spots)), "cloth_drag_n": round(drag, 3),
        })
    return rows
