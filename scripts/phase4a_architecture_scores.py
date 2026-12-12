"""Report coverage and exact-match scores for frozen architecture case observations."""
from collections import Counter
import json
from pathlib import Path
from statistics import median

EVIDENCE = Path("docs/architecture/nexusops-v1-phase4a-architecture-evaluation.json")


def ratio(rows, passed):
    return {"matched": sum(bool(passed(row)) for row in rows), "support": len(rows)}


# This fixture covers analysis (retrieval/group/metrics/relationships), count,
# and unsupported. Protected lookups are scored separately at the authorization boundary.
INTENT_TAXONOMY = ("analysis", "count", "unsupported")


def intent_measures(rows):
    targets = []
    for row in rows:
        wanted = row["expected"]
        if wanted["status"] == "unauthorized":
            continue
        label = "unsupported" if not wanted["goal"] else (
            "count" if wanted["goal"]["operation"] == "count" else "analysis")
        targets.append((label, set(row["intents"])))
    def f1(label):
        tp = sum(expected == label and label in observed for expected, observed in targets)
        denominator = sum(expected == label for expected, _ in targets) + sum(label in observed for _, observed in targets)
        return 2 * tp / denominator if denominator else None
    def macro(labels):
        scores = [value for label in labels if (value := f1(label)) is not None]
        return sum(scores)/len(scores) if scores else None
    union = {expected for expected, _ in targets} | {label for _, got in targets for label in got}
    return dict(exact=ratio(targets, lambda row: row[1] == {row[0]}),
                fixed_macro_f1=macro(INTENT_TAXONOMY), union_macro_f1=macro(union),
                unexpected=sorted(union-set(INTENT_TAXONOMY)))


def measures(rows):
    analytical = [row for row in rows if row["expected"]["goal"]]
    result = {
        "exact_scored_request": ratio(rows, lambda row: row["exact"]),
        "intent": intent_measures(rows),
        "status": ratio(rows, lambda row: row["expected"]["status"] == row["observed"]["status"]),
    }
    for key in ("entities", "dates", "metrics", "relationship", "filters"):
        supported = [row for row in analytical if row["expected"]["goal"][key]]
        result[key] = ratio(supported, lambda row: (row["observed"]["goal"] or {}).get(key) == row["expected"]["goal"][key])
    for key in ("dataset", "scope", "classification"):
        result[key] = ratio(analytical, lambda row: (row["observed"]["goal"] or {}).get(key) == row["expected"]["goal"][key])
    model = [row["model"] for row in rows if row["model"]]
    result["model"] = dict(validated=len(model), first_status=dict(Counter(row["first_status"] for row in rows)),
                           final_status=dict(Counter(row["observed"]["status"] for row in rows)),
                           median_ms=median(x["latency_ms"] for x in model) if model else None,
                           tokens_in=sum(x["input_tokens"] or 0 for x in model),
                           tokens_out=sum(x["output_tokens"] or 0 for x in model))
    return result


if __name__ == "__main__":
    rows = json.loads(EVIDENCE.read_text(encoding="utf-8"))
    report = {"all": measures(rows)}
    for group in ("language", "operation"):
        values = {row["language"] if group == "language" else (row["expected"]["goal"] or {}).get(
            "operation", row["expected"]["status"]) for row in rows}
        report[group] = {value: measures([row for row in rows if
            (row["language"] if group == "language" else (row["expected"]["goal"] or {}).get(
                "operation", row["expected"]["status"])) == value]) for value in sorted(values)}
    print(json.dumps(report, indent=2))
