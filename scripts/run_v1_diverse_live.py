"""Run bounded V1 live cases in the existing UI container without exporting credentials."""
import argparse
import base64
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import urllib.error
import urllib.request
import uuid

DATASET = "job_postings_synthetic_iran_ce"


def expected_count(client, skill, year=None):
    filters = [{"term": {"data_classification": "synthetic"}}, {"term": {"skills": skill}}]
    if year is not None:
        filters.append({"range": {"published_at": {
            "gte": f"{year}-01-01", "lt": f"{year + 1}-01-01"}}})
    result = client.search(index=DATASET, size=0, track_total_hits=True,
                           query={"bool": {"filter": filters}}, allow_partial_search_results=False)
    if result["timed_out"] or result["_shards"]["failed"] or result["hits"]["total"]["relation"] != "eq":
        raise RuntimeError("Independent count was incomplete.")
    return result["hits"]["total"]["value"]


def check_count(body, expected):
    evidence = body.get("evidence") or []
    return (body.get("status") == "verified" and len(evidence) == 1
            and evidence[0].get("dataset") == DATASET
            and evidence[0].get("scope") == "operational"
            and evidence[0].get("classification") == "synthetic"
            and evidence[0].get("complete") is True
            and bool(evidence[0].get("trace_id"))
            and evidence[0].get("data", {}).get("total_documents") == expected)


def worker(cases):
    from tools.conversation_memory import ConversationOwners
    from config import get_elasticsearch_client

    path = os.environ["NEXUSOPS_UI_STATE_FILE"]
    owners = ConversationOwners(Path(path))
    tokens = [owners.provision(), owners.provision()]
    ids = [owners.authenticate(t).authenticated_owner for t in tokens]
    results, sessions = [], {}

    def post(question, session, token):
        req = urllib.request.Request("http://127.0.0.1:8018/api/v1/chat",
            data=json.dumps({"question": question, "session_id": session}).encode(),
            headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=240) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            return error.code, {}

    try:
        with get_elasticsearch_client() as es:
            for case in cases:
                item = {"id": case["id"], "kind": case["kind"]}
                try:
                    session = sessions.get(case.get("parent"), "") if case.get("parent") else ""
                    if case.get("parent") and not session:
                        raise RuntimeError("Parent session unavailable.")
                    code, body = post(case["question"], session, tokens[case["kind"] == "isolation"])
                    sessions[case["id"]] = body.get("session_id", "")
                    evidence = body.get("evidence") or []
                    item.update(http=code, status=body.get("status"), request_id=body.get("request_id"),
                                session_id=body.get("session_id"),
                                traces=[e.get("trace_id") for e in evidence])
                    item["observed"] = [e.get("data") for e in evidence]
                    item["diagnostics"] = body.get("diagnostics", [])
                    item["answer"] = (body.get("answer") or "")[:500]
                    kind = case["kind"]
                    if kind in {"count", "followup"}:
                        expected = expected_count(es, case["skill"], case.get("year"))
                        item["expected"] = expected
                        passed = code == 200 and check_count(body, expected)
                        if kind == "followup":
                            passed = passed and body.get("session_id") == session
                    elif kind == "clarify":
                        passed = code == 200 and body.get("status") == "needs_clarification" and not evidence
                    elif kind == "isolation":
                        passed = code in (403, 404) and not evidence
                    elif kind == "memory":
                        saved_code, saved = post("سبک من را ذخیره کن detailed", "", tokens[0])
                        read_code, styled = post("در آگهی‌های مصنوعی بازار کار چند آگهی مهارت Git را ذکر کرده‌اند؟", "", tokens[0])
                        other_code, other = post("سبک من چیست", "", tokens[1])
                        expected = expected_count(es, "git")
                        item.update(expected=expected, memory_checks={
                            "saved_status": saved.get("status"), "styled_request_id": styled.get("request_id"),
                            "styled_trace": (styled.get("evidence") or [{}])[0].get("trace_id"),
                            "style_applied": (styled.get("answer") or "").startswith("گزارش نتیجهٔ تأییدشده:"),
                            "other_owner_has_no_style": other.get("answer") == "سبکی ذخیره نشده.",
                        })
                        passed = (code == saved_code == read_code == other_code == 200
                                  and saved.get("status") == "success" and check_count(styled, expected)
                                  and item["memory_checks"]["style_applied"]
                                  and item["memory_checks"]["other_owner_has_no_style"])
                    elif kind == "rank":
                        r = es.search(index=DATASET, size=0, allow_partial_search_results=False,
                            query={"term": {"data_classification": "synthetic"}},
                            aggs={"skills": {"terms": {"field": "skills", "size": 10000,
                                  "order": [{"_count": "desc"}, {"_key": "asc"}]}}})
                        expected = [(b["key"], b["doc_count"]) for b in r["aggregations"]["skills"]["buckets"][:10]]
                        data = evidence[0].get("data", {}) if evidence else {}
                        actual = [(b["key"][0], b["documents"]) for b in data.get("buckets", [])]
                        item.update(expected=expected, observed=actual, chart_present=bool(body.get("chart")))
                        passed = (code == 200 and body.get("status") == "verified" and len(evidence) == 1
                            and evidence[0].get("complete") is True and evidence[0].get("dataset") == DATASET
                            and evidence[0].get("classification") == "synthetic" and bool(evidence[0].get("trace_id"))
                            and not r["timed_out"] and not r["_shards"]["failed"]
                            and len(expected) == 10 and actual == expected and bool(body.get("chart")))
                    else:
                        raise ValueError("Unknown case kind.")
                    item["verdict"] = "PASS" if passed else "FAIL"
                except Exception as exc:
                    item.update(verdict="BLOCKED", error=type(exc).__name__)
                results.append(item)
    finally:
        # Only the two owners provisioned by this run and their associated state.
        with sqlite3.connect(path) as db:
            for table in ("v1_memory_policy", "v1_style_memory", "v1_named_memory",
                          "v1_evidence_memory", "v1_transcript_memory", "v1_chat_owner"):
                for owner in ids:
                    db.execute("DELETE FROM " + table + " WHERE owner=?", (owner,))
    return results


def main():
    if sys.argv[1:] == ["--worker"]:
        print(json.dumps(worker(json.load(sys.stdin)), ensure_ascii=True))
        return 0
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--container", required=True, help="Existing healthy UI container")
    parser.add_argument("--output", required=True, type=Path, help="New evidence file")
    parser.add_argument("--case", action="append", help="Run selected cases and their parent turns")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a new output file.")
    manifest = json.loads((root / "configs/acceptance/v1_diverse_live.json").read_text(encoding="utf-8"))
    cases = manifest["cases"]
    if args.case:
        by_id = {c["id"]: c for c in cases}
        selected = set(args.case)
        if not selected <= by_id.keys():
            parser.error("Unknown case ID.")
        for case_id in list(selected):
            parent = by_id[case_id].get("parent")
            while parent:
                selected.add(parent)
                parent = by_id[parent].get("parent")
        cases = [c for c in cases if c["id"] in selected]
    source = base64.b64encode(Path(__file__).read_bytes()).decode()
    command = ["docker", "exec", "-i", args.container, "python", "-c",
               "import base64; exec(base64.b64decode('" + source + "'))", "--worker"]
    result = subprocess.run(command, input=json.dumps(cases), text=True,
                            encoding="utf-8", capture_output=True, timeout=1800, check=False)
    if result.returncode:
        # Report only the exception class and final diagnostic line, never request bodies.
        lines = result.stderr.strip().splitlines()
        diagnostic = lines[-1][:250] if lines else "no diagnostic"
        raise RuntimeError("Live worker failed: " + diagnostic)
    cases = json.loads(result.stdout)
    verdict = "PASS" if all(c["verdict"] == "PASS" for c in cases) else "FAIL"
    report = {"suite_version": manifest["version"], "run_id": uuid.uuid4().hex,
              "verdict": verdict, "cases": cases,
              "limits": ["UI API live checks; browser rendering and n8n require separate evidence."]}
    with args.output.open("x", encoding="utf-8") as out:
        json.dump(report, out, ensure_ascii=False, indent=2)
        out.write("\n")
    print(json.dumps({"verdict": verdict, "cases": [(c["id"], c["verdict"]) for c in cases]}))
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
