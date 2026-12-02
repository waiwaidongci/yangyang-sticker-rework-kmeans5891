"""Represent adhesive residue microzones using fitted centroid profiles."""
import numpy as np
from sklearn.cluster import KMeans
from sklearn.metrics import silhouette_score
from sklearn.preprocessing import StandardScaler

from src.domain.numeric import matrix, number


FIELDS = ("residue_area_pct", "speck_count", "cloth_drag_n")
SEED = 17343


def evaluate(rows, params):
    locations = {(row["board"], row["position"]) for row in rows}
    if len(locations) != len(rows):
        raise ValueError("Each board position must have one measurement per batch.")
    values = matrix(rows, FIELDS)
    ordered = np.array(sorted(range(len(rows)), key=lambda i: rows[i]["id"]))
    shuffled = np.random.default_rng(SEED).permutation(ordered)
    holdout = shuffled[::5]
    fitting = np.delete(shuffled, np.s_[::5])
    if len(np.unique(values[fitting], axis=0)) < params.cluster_count:
        raise ValueError("There are fewer distinct fitting measurements than residue profiles.")

    scaler = StandardScaler().fit(values[fitting])
    features = scaler.transform(values)
    model = KMeans(n_clusters=params.cluster_count, n_init=15, random_state=SEED).fit(features[fitting])
    centroids = scaler.inverse_transform(model.cluster_centers_)
    order = sorted(range(params.cluster_count), key=lambda index: tuple(centroids[index]))
    distances = model.transform(features)[:, order]
    assignments = distances.argmin(axis=1)
    nearest = distances.min(axis=1)
    second = np.partition(distances, 1, axis=1)[:, 1]
    ambiguity = np.divide(nearest, second, out=np.zeros_like(nearest), where=second > 0)
    cutoff = max(0.22, float(np.quantile(nearest[fitting], 0.96)))
    held_labels = assignments[holdout]
    distinct_held = len(np.unique(held_labels))
    held_silhouette = (
        silhouette_score(features[holdout], held_labels)
        if 1 < distinct_held < len(holdout)
        else -1.0
    )

    profiles = [f"R{i + 1}" for i in range(params.cluster_count)]
    records = []
    for i, row in enumerate(rows):
        records.append({
            "id": row["id"], "board": row["board"], "position": row["position"],
            "residue_profile": profiles[assignments[i]], "residue_area_pct": row["residue_area_pct"],
            "cloth_drag_n": row["cloth_drag_n"], "centroid_distance": number(nearest[i]),
            "boundary_ratio": number(ambiguity[i]),
            "review": bool(nearest[i] > cutoff or ambiguity[i] >= 0.80),
        })
    return {
        "metrics": {
            "holdout_silhouette": number(held_silhouette),
            "holdout_centroid_distance": number(np.mean(nearest[holdout])),
            "fit_inertia": number(model.inertia_),
        },
        "diagnostics": {
            "fit_rows": len(fitting), "holdout_rows": len(holdout), "seed": SEED,
            "centroid_distance_cutoff": number(cutoff),
            "centroids": [
                {"residue_profile": label, **dict(zip(FIELDS, map(number, centroids[index])))}
                for label, index in zip(profiles, order)
            ],
        },
        "records": records,
    }
