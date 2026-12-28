from tools.agent.model_failover import HybridModelGateway
import os, json, pathlib, hashlib, base64, types, sys
module=types.ModuleType('tools.conversation_gateway')
module.__file__='package22-checkout/tools/conversation_gateway.py'
sys.modules[module.__name__]=module
source=base64.b64decode(globals().get("SOURCE") or os.environ["NEXUSOPS_PACKAGE22_SOURCE_BASE64"], validate=True)
exec(compile(source,module.__file__,'exec'),module.__dict__)
from tools.agent.llm_settings import load_v1_settings,load_v1_fallback_settings
from tools.agent.model_quota import QuotaSchedule
from tools.persian_ui.app import build_v1_model_gateway
p=pathlib.Path(os.environ['NEXUSOPS_V1_QUOTA_CHECKPOINT'])
assert p.is_file()
q=QuotaSchedule(p)
a,b=load_v1_settings(),load_v1_fallback_settings()
assert (a.provider,a.model,b.provider,b.model)==('groq','qwen/qwen3.8-27b','ollama','qwen3:8b')
assert os.getenv('NEXUSOPS_GROQ_STRICT_STRUCTURED_OUTPUTS','').strip()!='1'
g=build_v1_model_gateway(a,quota=q,fallback_settings=b)
if not isinstance(g, HybridModelGateway):
 raise RuntimeError("Expected the configured hybrid model gateway.")
report={'source_sha256':hashlib.sha256(source).hexdigest(),'responses':[],
        'shared_checkpoint':True,'cooldown_seconds_before':round(q.delay,2)}
def capture(leg):
 send=leg._send
 def wrapped(url,payload,**kwargs):
  s=payload.get('format') or payload['response_format']['json_schema']['schema']
  row={'provider':leg.settings.provider,'configured_model':leg.settings.model,
       'payload_bytes':len(json.dumps(payload).encode()),'schema_bytes':len(json.dumps(s).encode()),
       'system_bytes':len(payload['messages'][0]['content'].encode())}
  report['responses'].append(row)
  try:
   raw=send(url,payload,**kwargs)
  except Exception as e:
   import re
   m=re.fullmatch(r'Model provider HTTP (\d{3})\.',str(e))
   row.update(error=type(e).__name__,http_status=int(m[1]) if m else
       429 if type(e).__name__=='ModelRateLimitError' else None,
       retry_after=leg.quota_headers.get('retry-after'),quota_dimension=leg.quota_dimension)
   raise
  envelope=json.loads(raw)
  row.update(http_status=200,actual_model=envelope.get('model'),
             input_tokens=(envelope.get('usage') or {}).get('prompt_tokens',envelope.get('prompt_eval_count')))
  return raw
 leg._send=wrapped
capture(g.primary)
capture(g.fallback)
def run(invoke,name):
 try:
  result=invoke('Count synthetic job postings.')
  report[name]={'parser':'accepted','provider':result.provider,'model':result.model,
                'intent':result.intent,'goal_operations':[goal['operation'] for goal in result.goals]}
 except Exception as e:
  report[name]={'parser':'failed','error':type(e).__name__}
if q.delay>0:
 report['primary']={'parser':'unattempted','reason':'shared_quota_cooldown','dimension':q.state.get('dimension'),'retry_after':q.state.get('headers',{}).get('retry-after')}
else:
 run(g.classify,'hybrid')
 report['hybrid_attempts']=list(g.last_attempts)
if not any(r['provider']=='ollama' for r in report['responses']):
 run(g.fallback.classify,'fallback_leg')
report['cooldown_seconds_after']=round(q.delay,2)
report['diagnostics']={'groq':g.primary.last_semantic_diagnostics,'ollama':g.fallback.last_semantic_diagnostics}
print(json.dumps(report,indent=2))
