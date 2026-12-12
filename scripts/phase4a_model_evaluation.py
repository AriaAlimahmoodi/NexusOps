"""Compare approved candidates on synthetic questions; the runtime retains its Groq credential."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
import subprocess
from time import monotonic

from tools.agent.llm_settings import LLMSettings, load_v1_settings
from tools.conversation_gateway import ModelGateway, ModelRateLimitError, parse_retry_after

GROQ_TRANSPORT = """
import os,sys,httpx
payload=json.load(sys.stdin)
url=os.environ.get('NEXUSOPS_LLM_BASE_URL','https://api.groq.com/openai/v1').rstrip('/')+'/chat/completions'
with httpx.Client(timeout=40,follow_redirects=False) as client:
    r=client.post(url,json=payload,headers={'Authorization':'Bearer '+os.environ['GROQ_API_KEY']})
    if not r.is_success:
        retry = r.headers.get('retry-after', '')
        if r.status_code == 429:
            sys.exit('HTTP 429 retry-after=' + retry)
        sys.exit('HTTP '+str(r.status_code))
    if len(r.content)>65536: sys.exit('Oversized response')
    sys.stdout.buffer.write(r.content)
"""


class RuntimeGateway(ModelGateway):
    def _send(self, url, payload):
        command = ["docker", "exec", "-i", "nexusops-local-mcp-1", "python", "-c", "import json\n"+GROQ_TRANSPORT]
        try:
            result = subprocess.run(command, input=json.dumps(payload).encode(), capture_output=True, timeout=45)
        except subprocess.TimeoutExpired:
            raise RuntimeError("Runtime timeout") from None
        if result.returncode:
            error = result.stderr.decode(errors="replace").strip()
            if error.startswith("HTTP 429 retry-after="):
                retry = error.partition("retry-after=")[2]
                raise ModelRateLimitError(parse_retry_after(retry))
            raise RuntimeError(error if error.startswith("HTTP ") else "Runtime transport failed")
        return result.stdout


def evaluate(model, split):
    cases = json.loads(Path("tests/phase4a_model_cases.json").read_text(encoding="utf-8-sig"))[split]
    if model.startswith("qwen3:"):
        gateway = ModelGateway(load_v1_settings(env={"NEXUSOPS_V1_UNDERSTANDING_PROVIDER":"ollama",
                                                     "NEXUSOPS_V1_UNDERSTANDING_MODEL":model}))
    else:
        gateway = RuntimeGateway(LLMSettings("groq","https://api.groq.com/openai/v1",model,"",40))
    rows = []
    for language, text, intents, entities, periods in cases:
        start = monotonic()
        try:
            call = gateway.classify(text)
            actual = asdict(call)
        except (RuntimeError, ValueError) as exc:
            actual = {"error": str(exc)}
        expected = {"intents": intents, "entities": entities, "periods": periods}
        matches = {k:set(v)==set(actual.get(k,[])) and "error" not in actual for k,v in expected.items()}
        rows.append(dict(language=language,text=text,expected=expected,observed=actual,matches=matches,
                         duration_ms=round((monotonic()-start)*1000,1)))
    return rows

if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("split",choices=["dev","heldout"])
    parser.add_argument("models",nargs="+")
    args=parser.parse_args()
    path=Path("docs/architecture/nexusops-v1-phase4a-evaluation.json")
    data=json.loads(path.read_text(encoding="utf8")) if path.exists() else {}
    for model in args.models:
        rows=evaluate(model,args.split)
        data.setdefault(args.split,{})[model]=rows
        path.write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
        print(model, sum(all(r["matches"].values()) for r in rows),sum(r["matches"]["intents"] for r in rows),flush=True)
