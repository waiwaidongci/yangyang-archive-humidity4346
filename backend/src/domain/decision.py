"""Handoff criterion for 档案柜吸湿工况归类."""


RULE = {"metric": 'ambiguous_fraction', "operator": '<=', "threshold": 0.25,
        "success_action": 'assign_humidity_buffer_groups', "fallback_action": 'review_mixed_drawer_cycles'}


def handoff(result):
    value = result["metrics"][RULE["metric"]]
    eligible = value <= RULE["threshold"]
    return {
        **RULE, "observed": value, "eligible": eligible,
        "action": RULE["success_action"] if eligible else RULE["fallback_action"],
        "review_ids": [row["id"] for row in result["records"] if row["review"]],
    }
