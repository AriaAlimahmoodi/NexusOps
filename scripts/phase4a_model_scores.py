"""Compute Phase 4A semantic evaluation metrics from saved predictions."""
from datetime import datetime, timezone
from pathlib import Path
import json
from statistics import median
from tools.conversation_semantics import interpret_period

EXPECTED_DATES = {"۲۰۲۵": ("2025-01-01","2026-01-01"), "سال آینده": ("2027-03-21","2028-03-20"),
                  "March 2023": ("2023-03-01","2023-04-01"), "2021": ("2021-01-01","2022-01-01")}

def score(rows):
    def items(row, side, keys):
        return {(key,v) for key in keys for v in row[side].get(key,())}
    def f1(keys, label=None):
        tp=fp=fn=0
        for row in rows:
            expected=items(row,"expected",keys)
            observed=items(row,"observed",keys)
            if label:
                expected={x for x in expected if x[1]==label}
                observed={x for x in observed if x[1]==label}
            tp+=len(expected & observed)
            fp+=len(observed-expected)
            fn+=len(expected-observed)
        return 2*tp/(2*tp+fp+fn) if tp+fp+fn else None
    labels=sorted({v for r in rows for side in ("expected","observed") for v in r[side].get("intents",[])})
    oos=[r for r in rows if "unsupported" in r["expected"]["intents"]]
    return dict(n=len(rows),intent_exact=sum(r["matches"]["intents"] for r in rows),
                macro_f1=sum(f1(["intents"],v) or 0.0 for v in labels)/len(labels) if labels else None,
                slot_micro_f1=f1(["entities","periods"]),entity_f1=f1(["entities"]),
                semantic_projection_exact=sum(all(r["matches"].values()) for r in rows),
                valid=sum("error" not in r["observed"] for r in rows),
                oos_hits=sum("unsupported" in r["observed"].get("intents",[]) for r in oos),oos_support=len(oos),
                median_ms=median(r["duration_ms"] for r in rows),
                input_tokens=sum(r["observed"].get("input_tokens") or 0 for r in rows),
                output_tokens=sum(r["observed"].get("output_tokens") or 0 for r in rows))

if __name__=="__main__":
    path=Path("docs/architecture/nexusops-v1-phase4a-evaluation.json")
    data=json.loads(path.read_text(encoding="utf8"))
    data["scores"]={split:{model:{group:score([r for r in rows if group=="all" or r["language"]==group])
                                 for group in ("all","fa","en","mixed")} for model,rows in data[split].items()}
                    for split in ("dev","heldout")}
    dates=[]
    for row in next(iter(data["heldout"].values())):
        for span in row["expected"]["periods"]:
            period=interpret_period(span,datetime(2026,12,12,tzinfo=timezone.utc)) if span in row["observed"].get("periods",[]) else None
            observed=(str(period.start),str(period.end_exclusive)) if period else None
            dates.append(dict(span=span,expected=EXPECTED_DATES[span],observed=observed,passed=observed==EXPECTED_DATES[span]))
    data["heldout_dates"]=dates
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
