"""Handoff criterion for 公益导视贴纸残胶复擦分组."""


RULE = {"metric": 'holdout_silhouette', "operator": '>=', "threshold": 0.46,
        "success_action": 'release_wayfinding_rework_batches', "fallback_action": 'repeat_residue_coupon_check'}


def handoff(result):
    value = result["metrics"][RULE["metric"]]
    eligible = value >= RULE["threshold"]
    return {
        **RULE, "observed": value, "eligible": eligible,
        "action": RULE["success_action"] if eligible else RULE["fallback_action"],
        "review_ids": [row["id"] for row in result["records"] if row["review"]],
    }
