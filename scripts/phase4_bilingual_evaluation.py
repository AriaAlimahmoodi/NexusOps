"""Score frozen bilingual labels through the canonical service and configured model."""
from collections import Counter
import json
from pathlib import Path
from tools.agent.llm_settings import load_llm_settings
from tools.conversation import Conversation, ModelGateway

def evaluate():
    cases = json.loads(Path("tests/phase4_heldout.json").read_text(encoding="utf-8-sig"))
    gateway = ModelGateway(load_llm_settings())
    rows = []
    for text, expected in cases:
        turn = Conversation(gateway).respond(text)
        call = turn.model_call
        actual = list(call.intents) if call else [turn.intent]
        rows.append(dict(text=text, language=turn.message.language, expected=expected, observed=actual,
                         exact=set(actual)==set(expected), telemetry=vars(call) if call else None))
    labels = sorted({v for row in rows for v in row["expected"]+row["observed"]})
    scores = {}
    for label in labels:
        expected = sum(label in r["expected"] for r in rows)
        observed = sum(label in r["observed"] for r in rows)
        both = sum(label in r["expected"] and label in r["observed"] for r in rows)
        scores[label] = dict(support=expected, predicted=observed, f1=2*both/(expected+observed))
    return dict(cases=rows, exact=sum(r["exact"] for r in rows), total=len(rows), scores=scores,
                macro_f1=sum(s["f1"] for s in scores.values())/len(scores))

if __name__ == "__main__":
    path = Path("docs/architecture/nexusops-v1-phase4-acceptance.json")
    evidence = json.loads(path.read_text(encoding="utf8"))
    evidence["bilingual_heldout"] = evaluate()
    path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2)+"\n", encoding="utf8")
