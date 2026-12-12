"""Score exact planner-contract projections and their component fields."""
from collections import Counter
import json
from pathlib import Path
from statistics import median

ROOT = Path("docs/architecture")
PREFIX = "nexusops-v1-phase4a-stabilization-"


def ratio(flags):
    flags = list(flags)
    return dict(correct=sum(flags), cases=len(flags))


def macro_f1(intent_sets, labels):
    scores = []
    for label in labels:
        denominator = sum(label in want for want,_ in intent_sets) + sum(label in got for _,got in intent_sets)
        if denominator:
            scores.append(2 * sum(label in want and label in got for want,got in intent_sets) / denominator)
    return sum(scores) / len(scores) if scores else None


def scores(rows):
    goals = []
    intent_sets = []
    for row in rows:
        wanted = row["expected"]["goals"]
        observed = row["observed"]["goals"]
        goals.extend((goal, observed[i] if i < len(observed) else {}) for i, goal in enumerate(wanted))
        intent_sets.append(({ "count" if g["operation"] == "count" else "analysis" for g in wanted},
                            set(row["intents"])))
    matched_fields = {
        key: ratio(w.get(key) == g.get(key) for w,g in goals if not nonempty or w.get(key))
        for key, nonempty in (("dataset", False), ("scope", False), ("classification", False),
                             ("entities", True), ("filters", True), ("dates", True), ("metrics", True),
                             ("relationship", True), ("format", True))
    }
    calls = [row["proposal"] for row in rows if row["proposal"]]
    return dict(
        exact=ratio(row["exact"] for row in rows),
        intent=ratio(want == got for want,got in intent_sets),
        fixed_intent_macro_f1=macro_f1(intent_sets, ("analysis", "count")),
        union_intent_macro_f1=macro_f1(intent_sets, {label for want,got in intent_sets for label in want|got}),
        matched_fields=matched_fields,
        explicit_reference=ratio(g.get("scope") == "reference" and g.get("dataset") == w.get("dataset")
                                 and g.get("classification") == w.get("classification")
                                 for w,g in goals if w["scope"] == "reference"),
        multi_goal=ratio(row["exact"] for row in rows if len(row["expected"]["goals"]) > 1),
        first_status=dict(Counter(row["first_status"] for row in rows)),
        final_status=dict(Counter(row["observed"]["status"] for row in rows)),
        successful_model_outputs=len(calls),
        median_model_ms=median(x["duration_ms"] for x in calls) if calls else None,
        input_tokens=sum(p["input_tokens"] or 0 for p in calls),
        output_tokens=sum(p["output_tokens"] or 0 for p in calls),
    )


if __name__ == "__main__":
    def load(suffix):
        return json.loads((ROOT / (PREFIX + suffix + ".json")).read_text(encoding="utf-8"))
    rows = load("evaluation") + load("controls")
    result = dict(heldout=scores(rows),
                  by_language={lang:scores([r for r in rows if r["language"]==lang])
                               for lang in ("en","fa","mixed")},
                  replay=ratio(row["exact"] for row in load("replay")))
    print(json.dumps(result, indent=2))
