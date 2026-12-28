from collections import Counter
from dataclasses import asdict, dataclass

from tools.computational_engine.metric_scroll import _wire_evidence


def test_counter_counts_survive_mcp_dataclass_serialization():
    @dataclass
    class Result:
        evidence: dict

    evidence = {"employment": {6: Counter(employed=729, missing=349)}}
    wire = asdict(Result(_wire_evidence(evidence)))["evidence"]
    assert wire == {"employment": {"6": {"employed": 729, "missing": 349}}}
