"""Summarize measured Phase 4A cases without folding blocked checks into successes."""
from collections import Counter
import json
from pathlib import Path
from statistics import median

from scripts.phase4a_semantic_evaluation import RESULTS


def score(rows):
    statuses = Counter(row["observed"]["status"] for row in rows)
    models = [row["model"] for row in rows if row["model"]]
    groups = {}
    for key in ("intents", "entities"):
        overlap, expected, actual = Counter(), Counter(), Counter()
        for row in rows:
            want, got = set(row["expected"][key]), set(row["observed"][key])
            overlap.update(want & got)
            expected.update(want)
            actual.update(got)
        labels = expected.keys() | actual.keys()
        groups[key] = {
            "support": sum(expected.values()),
            "micro_f1": 2 * sum(overlap.values()) / (sum(expected.values()) + sum(actual.values())),
            "macro_f1": sum(2 * overlap[label] / (expected[label] + actual[label]) for label in labels) / len(labels),
        }
    unsupported = [row for row in rows if "unsupported" in row["expected"]["intents"]]
    return dict(cases=len(rows), exact_intents=sum(row["matches"]["intents"] for row in rows),
                exact_scored_fields=sum(all(row["observed"][k] == v for k, v in row["expected"].items()) for row in rows),
                unsupported_support=len(unsupported),
                unsupported_recalled=sum("unsupported" in row["observed"]["intents"] for row in unsupported),
                validated=len(models), infrastructure_failures=statuses["infrastructure_failure"],
                validation_failures=len(rows)-len(models)-statuses["infrastructure_failure"],
                model_median_ms=median(m["duration_ms"] for m in models) if models else None,
                tokens_in=sum(m["input_tokens"] or 0 for m in models),
                tokens_out=sum(m["output_tokens"] or 0 for m in models), **groups)


if __name__ == "__main__":
    rows = json.loads(RESULTS.read_text(encoding="utf-8"))
    scores = {"all": score(rows)}
    for language in ("fa", "en", "mixed"):
        group = [row for row in rows if row["language"] == language]
        if group:
            scores[language] = score(group)
    print(json.dumps(scores, indent=2))
