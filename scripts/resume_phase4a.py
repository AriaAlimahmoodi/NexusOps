"""Resume the Phase 4A frozen fixtures under a shared provider quota checkpoint."""
from argparse import ArgumentParser
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
import os

from scripts.phase4a_model_evaluation import RuntimeGateway
from scripts.phase4a_stabilization_evaluation import ROOT, FROZEN, evaluate
from scripts.verify_nexusops_v1_phase3 import _reader
from tools.adapters.elasticsearch_adapter import ElasticsearchAdapter
from tools.agent.llm_settings import LLMSettings, load_v1_fallback_settings
from tools.agent.model_failover import HybridModelGateway
from tools.conversation_gateway import ModelGateway
from tools.agent.model_quota import QuotaSchedule
from tools.analytical_access import AnalyticalAccess
import json

FIXTURE_DIGESTS = {
    "live": "f064552d26ee8a8b402d4ff46ec0f02dbfde301047af7d30715913df2cbd23b7",
    "controls": "a5320ee5cd06773b1504b2b61829f0cadc03d6793ad163cc9f43571169040236",
}


def frozen_cases(fixture, suffix):
    cases = json.loads(fixture.read_text(encoding="utf-8-sig"))
    canonical = json.dumps(cases, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    if sha256(canonical).hexdigest() != FIXTURE_DIGESTS[suffix]:
        raise ValueError("Frozen fixture changed; create a separately versioned run.")
    return cases


@contextmanager

def exclusive_run(path):
    with path.open("a+b") as lock:
        if os.name == "nt":
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def resume(directory, *, hybrid=True):
    quota_path = directory / "groq-phase4-quota.json"
    seed_quota = ROOT / "nexusops-v1-phase4a-v4-quota.json"
    if not seed_quota.exists():
        seed_quota = ROOT / "nexusops-v1-phase4a-v3-continuation-quota.json"
    if not quota_path.exists() and seed_quota.exists():
        quota_path.write_bytes(seed_quota.read_bytes())
    budget = QuotaSchedule(quota_path)
    if budget.delay > 0 and not hybrid:
        print(f"PAUSED: {budget.state.get('dimension')} retry in {budget.delay:.0f} seconds", flush=True)
        return
    primary = RuntimeGateway(LLMSettings("groq","https://api.groq.com/openai/v1","qwen/qwen3.8-27b","",40),
                             quota=budget if hybrid else None)
    model = HybridModelGateway(primary, ModelGateway(load_v1_fallback_settings())) if hybrid else primary
    with _reader("nexusops-local-mcp-1") as transport:
        access = AnalyticalAccess(ElasticsearchAdapter(transport))
        for suffix, fixture in (("live", FROZEN), ("controls", Path("tests/phase4a_stabilization_controls_cases.json"))):
            output = directory / f"nexusops-v1-phase4a-v4-{'hybrid-' if hybrid else ''}{suffix}.json"
            seed = ROOT / f"nexusops-v1-phase4a-v4-{suffix}.json"
            previous = directory / seed.name
            if hybrid and previous.exists():
                seed = previous
            if not output.exists() and seed.exists():
                if hybrid:
                    rows = json.loads(seed.read_text(encoding="utf-8-sig"))
                    for row in rows:
                        row["imported_from"] = seed.name
                        if row.get("proposal"):
                            row["proposal"]["provider"] = "groq"
                            row["proposal"]["routing_reason"] = "prior_v4_observation"
                    output.write_text(json.dumps(rows,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
                else:
                    output.write_bytes(seed.read_bytes())
            cases = frozen_cases(fixture, suffix)
            evaluate(cases, access, model, output, quota=None if hybrid else budget, hybrid=hybrid)
            if model.last_rate_limit or (hybrid and model.last_attempts and
                    model.last_attempts[-1]["outcome"] in {"transport_unavailable", "provider_error"}):
                break


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--checkpoint-dir", type=Path, required=True)
    parser.add_argument("--groq-only", action="store_true", help="Reproduce the historical single-provider mode.")
    args = parser.parse_args()
    args.checkpoint_dir.mkdir(parents=True, exist_ok=True)
    with exclusive_run(args.checkpoint_dir / "groq-phase4.lock"):
        resume(args.checkpoint_dir, hybrid=not args.groq_only)
