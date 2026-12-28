"""Run independent persistent-memory and lifecycle scenarios in isolated SQLite stores."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from tools.analytical_access import ReadResult
from tools.conversation_memory import ConversationOwners

DEFAULT = Path("tests/phase4_an_memory_v1.json")


def evidence(operation, data, *, scope="operational", classification="synthetic", filters=()):
    relationship = operation if operation in {"course_witness", "witness_market_skill", "profile_status_person"} else None
    return ReadResult(
        status=data.get("_status", "success"), operation="relationship" if relationship else operation,
        dataset="synthetic-catalog", source="source-alias", scope=scope, classification=classification, grain={},
        count_unit="documents", data={key:value for key,value in data.items() if not key.startswith("_")},
        filters=filters, complete=data.get("_complete", True), provenance={}, duration_ms=0, trace_id="trace-fixture",
        requests=1, relationship=relationship)


def save(memory, key, total, **options):
    memory.archive_evidence(key, "origin-session", [evidence("count", {"total_documents":total}, **options)])


def totals(memory, key):
    record = memory.archived_count(key)
    return [entry["total"] for entry in record["evidence"]] if record else None


def collection(action, number, owners, token, second_token):
    owner = owners.authenticate(token)
    if action == "multi-result":
        for i in range(1,5):
            save(owner, f"req-{i}", number+i)
        return sorted(item["request_id"] for item in owners.authenticate(token).list_archived_evidence())
    if action == "capacity":
        for i in range(number):
            save(owner, f"req-{i}", i)
        return [len(owner.list_archived_evidence()), owner.archived_count("req-0") is not None]
    if action == "owner-collision":
        other = owners.authenticate(second_token)
        other.enable()
        save(owner, "same", number)
        save(other, "same", number+1)
        owner_totals, other_totals = totals(owner, "same"), totals(other, "same")
        if not owner_totals or not other_totals:
            raise RuntimeError("Expected both owners to have archived totals.")
        return [owner_totals[0], other_totals[0]]
    if action == "idempotent":
        save(owner, "same", number)
        save(owner, "same", number+1)
        saved = totals(owner, "same")
        if not saved:
            raise RuntimeError("Expected an archived total.")
        return saved[0]
    if action == "metadata":
        save(owner, "meta", number)
        saved = owner.archived_count("meta")
        item = saved["evidence"][0]
        return [saved["conversation_id"],item["source"],item["trace_id"],item["scope"],item["classification"],saved["historical"]]
    if action == "constraint-shape":
        filters = ({"field":{"name":"skills"},"operator":"neq","value":"synthetic private value"},)
        save(owner, "constraints", number, filters=filters)
        return owner.archived_count("constraints")["evidence"][0]["constraints"]
    if action == "expire":
        save(owner, "stale", number)
        with closing(sqlite3.connect(owners.path)) as db, db:
            db.execute("UPDATE v1_evidence_memory SET expires=? WHERE request_id=?",
                       ("2020-01-01T00:00:00+00:00","stale"))
        return [owner.archived_count("stale"),len(owner.list_archived_evidence())]
    if action == "reference":
        save(owner, "ref", number, scope="reference", classification="real")
        item = owner.archived_count("ref")["evidence"][0]
        return [item["scope"],item["classification"]]
    if action == "unknown":
        return owner.archived_count("absent")
    if action == "compound":
        owner.archive_evidence("compound", "origin-session", [
            evidence("count", {"total_documents":number+i}) for i in range(4)])
        return totals(owner, "compound")
    if action == "parallel":
        def worker(index):
            save(owners.authenticate(token),f"req-{index}",index)
        with ThreadPoolExecutor(max_workers=4) as executor:
            list(executor.map(worker, range(number)))
        return len(owner.list_archived_evidence())
    raise ValueError(f"Unknown collection action {action}")


def lifecycle(action, number, owners, token, second_token):
    owner = owners.authenticate(token)
    if action == "forget-archive":
        save(owner,"saved",number)
        return [owner.forget_archived_count("saved"),owner.forget_archived_count("saved"),owner.archived_count("saved")]
    if action == "foreign-forget":
        save(owner,"saved",number)
        other = owners.authenticate(second_token)
        forgotten = other.forget_archived_count("saved")
        saved = totals(owner, "saved")
        if not saved:
            raise RuntimeError("Expected an archived total.")
        return [forgotten, saved[0]]
    if action == "disable-clears":
        save(owner,"saved",number)
        owner.remember("preference","language","en","fixture","message")
        owner.disable()
        owner.enable()
        return [owner.archived_count("saved"),owner.recall("preference","language"),owner.list_archived_evidence()]
    if action == "correct-language":
        owner.remember("preference","language","en","fixture","old")
        owners.authenticate(token).remember("preference","language","fa","fixture","new")
        return owner.recall("preference","language")
    if action == "forget-fact":
        owner.remember("fact","study_level","master","fixture","message")
        return [owner.forget_named("fact","study_level"),owner.forget_named("fact","study_level"),
                owner.recall("fact","study_level")]
    if action == "expired-named":
        owner.remember("preference","language","fa","fixture","message",
                       expires=datetime(2020,1,1,tzinfo=timezone.utc))
        return owner.recall("preference","language")
    if action == "forbidden-value":
        return owner.remember("preference","language","synthetic secret","fixture","message")
    if action == "disabled-write":
        owner.disable()
        return owner.remember("preference","language","en","fixture","message")
    if action == "same-named-key":
        other = owners.authenticate(second_token)
        other.enable()
        owner.remember("preference","language","en","fixture","message")
        other.remember("preference","language","fa","fixture","message")
        return [owner.recall("preference","language"),other.recall("preference","language")]
    if action == "reenable":
        owner.disable()
        owner.enable()
        save(owner,"new",number)
        saved = totals(owner, "new")
        if not saved:
            raise RuntimeError("Expected an archived total.")
        return saved[0]
    raise ValueError(f"Unknown lifecycle action {action}")


def run_case(database, mode, action, data, expected):
    owners = ConversationOwners(database)
    token, other = owners.provision(), owners.provision()
    owner = owners.authenticate(token)
    if not isinstance(data, dict) or data.get("_enabled", True):
        owner.enable()
    try:
        if mode in {"archive","reject"}:
            owner.archive_evidence("evidence","origin-session", [evidence(action,data)]*data.get("_size",1))
            archived = ConversationOwners(database).authenticate(token).archived_count("evidence")
            if archived is None:
                raise RuntimeError("Expected archived evidence.")
            item = archived["evidence"][0]
            actual = [expected[0],item.get(expected[0])] if mode == "archive" else "unexpectedly accepted"
            if "synthetic secret" in json.dumps(item):
                actual = "raw values persisted"
        elif mode == "collection":
            actual = collection(action,data,owners,token,other)
        elif mode == "preference":
            kind, name = action.split(":")
            owner.remember(kind,name,data,"fixture","message")
            actual = ConversationOwners(database).authenticate(token).recall(kind,name)
        elif mode == "lifecycle":
            actual = lifecycle(action,data,owners,token,other)
        else:
            raise ValueError(f"Unknown memory mode {mode}")
    except (ValueError, PermissionError, sqlite3.Error) as exc:
        actual = type(exc).__name__
    return actual


def evaluate(path):
    fixture = json.loads(path.read_text(encoding="utf-8-sig"))
    rows = []
    identifiers = set()
    with TemporaryDirectory(prefix="nexusops-an-memory-") as directory:
        for case_id, mode, action, data, expected in fixture["cases"]:
            if case_id in identifiers:
                raise ValueError(f"Duplicate acceptance identifier {case_id}")
            identifiers.add(case_id)
            actual = run_case(Path(directory)/f"{case_id}.sqlite3",mode,action,data,expected)
            rows.append(dict(id=case_id, mode=mode, action=action, expected=expected, actual=actual, passed=expected==actual))
    return dict(suite_version=fixture["version"], mode="controlled SQLite",
                fixture_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                passed=sum(row["passed"] for row in rows), observed=len(rows), results=rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--fixture", type=Path, default=DEFAULT)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = evaluate(args.fixture)
    print(f'{report["passed"]}/{report["observed"]} memory cases passed.')
    if args.output:
        args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    raise SystemExit(0 if report["passed"] == report["observed"] else 1)
