"""Publish only the verified synthetic Iran CE outcomes pilot after approval."""
from argparse import ArgumentParser
from collections import Counter
from contextlib import contextmanager, closing
from itertools import groupby
import hashlib
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from elasticsearch.helpers import scan

from scripts.generate_student_outcomes_iran_ce import generate, load_config, load_main_config, validate
from scripts.generate_completed_courses import dump, from_live
from scripts.generate_academic_paths import from_live as academic_from_live
from tools.atomic_data_publisher import _PUBLISH_LOCK, _body, _flush_actions
from tools.datasets.student_outcomes import DATASET_ID, outcomes_mapping

PILOT_SHA256 = "6e0a58abab3640ae8088645a212aa10ccbfc2a3ac6110e093a4dbd8f49366121"
COUNTS = {"student_profile": 120, "student_status": 670,
          "course_feedback": 261, "graduate_outcome": 266}

MAIN_SHA256 = "2e8fd578ebca8aa1e41d895909705ddd1725281edcf4fe7c9577bdcb19baa640"
MAIN_BATCH = "synthetic-iran-ce-student-outcomes-main-v1"
MAIN_GENERATOR_COMMIT = "8dcae63ad1b1364c5a04551849c43ef195abac97"
MAIN_COUNTS = {"student_profile": 12000, "student_status": 76684,
               "course_feedback": 22526, "graduate_outcome": 24845}
PILOT_INDEX = f"{DATASET_ID}__v_{PILOT_SHA256[:16]}"
MAIN_INDEX = f"{DATASET_ID}__v_{MAIN_SHA256[:16]}"
COMPLETION_INDEX = f"{DATASET_ID}__v_completed_bfb35c1cad4e3d21"
COMPLETION_DIGEST = "bfb35c1cad4e3d21db0963d9d07dd2c0b8013f4054231b6239719a7f81267801"
ACADEMIC_INDEX = f"{DATASET_ID}__v_academic_05f5958e676c7791"


def completion_mapping():
    mapping = outcomes_mapping()
    mapping["properties"].update({
        field: {"type": "keyword"} for field in (
            "completion_status", "degree_episode_id", "status_record_id", "track", "requirement_category",
            "choice_group", "course_source_sha256", "course_source_url", "rule_version",
        )
    })
    mapping["properties"].update(completed_on={"type": "date"}, credits={"type": "integer"})
    return mapping


def academic_mapping():
    mapping = completion_mapping()
    mapping["properties"].update({
        field: {"type": "keyword"} for field in (
            "component_id", "component_type", "component_status", "research_topic",
            "episode_status", "rule_applicability", "track_provenance", "catalog_program_id",
            "attempt_status", "completion_record_id", "path_completeness", "path_blocker",
        )
    })
    mapping["properties"].update({field: {"type": "integer"} for field in (
        "rule_source_pages", "term_number", "completed_catalog_course_count",
    )})
    return mapping


def publish_academic_v2(client, *, apply=False):
    from scripts.generate_academic_paths_v2 import extend
    from scripts.generate_completed_courses import read

    def snapshot(index):
        return {hit["_id"]: dump(hit["_source"]) for hit in scan(
            client, index=index, size=1000, allow_partial_search_results=False,
        )}

    def source_inputs():
        return (
            list(read(client, "curriculum_catalog_national_real", {"term": {"record_type": "course_membership"}})),
            list(read(client, "curriculum_program_rules_national_real", {"term": {"data_classification": "real"}})),
        )

    with _PUBLISH_LOCK:
        previous = _target(client)
        if not apply and previous != ACADEMIC_INDEX:
            raise RuntimeError("Dry run requires the pinned academic alias; use the verified publication replay after promotion.")
        source = ACADEMIC_INDEX if apply else DATASET_ID
        original = snapshot(source)
        if len(original) != 219676 or any(json.loads(body)["record_id"] != identity for identity,body in original.items()):
            raise RuntimeError("Baseline count or record identity drifted")
        catalog, rules = source_inputs()
        rows, replaced = extend((json.loads(body) for body in original.values()), catalog, rules)
        expected = {r["record_id"]: dump(r) for r in rows}
        del rows
        replay, replay_replaced = extend((json.loads(body) for body in original.values()), catalog, rules)
        if replay_replaced != replaced or any(expected.get(r["record_id"]) != dump(r) for r in replay):
            raise RuntimeError("Academic V2 changed on deterministic replay")
        if len(replay) != len(expected):
            raise RuntimeError("Academic V2 replay count drifted")
        digest = hashlib.sha256()
        for identity in sorted(expected):
            digest.update(expected[identity].encode())
            digest.update(b"\n")
        digest = digest.hexdigest()
        staging = f"{DATASET_ID}__v_academic2_{digest[:16]}"
        result = dict(staging=staging,digest=digest,total=len(replay),superseded=replaced,
                      record_types=dict(Counter(r["record_type"] for r in replay)))
        unchanged = {"student_profile","student_status","graduate_outcome","course_feedback","completed_course"}
        if any(expected.get(i) != item for i,item in original.items()
               if json.loads(item)["record_type"] in unchanged):
            raise RuntimeError("An existing outcome or completed-course document changed")
        del replay
        mapping = academic_mapping()
        mapping["properties"].update({field: {"type":"keyword"} for field in (
            "selection_provenance","linked_prior_episode_id","advisor_plan_provenance",
            "qualifying_course_ids","history_provenance",
        )})
        if not apply:
            return dict(result,status="verified_dry_run")
        if previous not in {ACADEMIC_INDEX,staging}:
            raise RuntimeError("Unexpected academic V2 predecessor")

        def verify():
            if snapshot(staging) != expected or _body(client.indices.get_mapping(index=staging))[staging]["mappings"] != mapping:
                raise RuntimeError("Academic V2 staged readback or mapping mismatch")

        if previous == staging:
            verify()
            return dict(result,status="already_present")
        if not _body(client.indices.create(index=staging,mappings=mapping)).get("acknowledged"):
            raise RuntimeError("Academic V2 index creation not acknowledged")
        keys = sorted(expected)
        for start in range(0,len(keys),400):
            _flush_actions(client,[{"_index":staging,"_id":identity,"_op_type":"create",
                "_source":json.loads(expected[identity])} for identity in keys[start:start+400]])
        client.indices.refresh(index=staging)
        verify()
        if snapshot(ACADEMIC_INDEX) != original or _target(client) != previous:
            raise RuntimeError("Academic V2 predecessor drifted")
        current_catalog,current_rules = source_inputs()
        if sorted(map(dump,current_catalog)) != sorted(map(dump,catalog)) or sorted(map(dump,current_rules)) != sorted(map(dump,rules)):
            raise RuntimeError("National curriculum inputs drifted")
        moved = _body(client.indices.update_aliases(actions=[
            {"remove":{"index":previous,"alias":DATASET_ID,"must_exist":True}},
            {"add":{"index":staging,"alias":DATASET_ID,"is_write_index":False}},
        ]))
        if not moved.get("acknowledged") or moved.get("errors") or _target(client)!=staging:
            raise RuntimeError("Academic V2 promotion uncertain; inspect the alias")
        return dict(result,status="published")


@contextmanager
def stage_main(path):
    """Validate the exact input on private disk, keeping at most one person in memory."""
    config = load_main_config()
    if config["batch"] != MAIN_BATCH:
        raise ValueError("Main scenario batch differs from the publication contract.")
    mapping = outcomes_mapping()
    counts, programs = Counter(), Counter()
    digest = hashlib.sha256()
    with TemporaryDirectory(prefix="nexusops-outcomes-") as directory, closing(
        sqlite3.connect(Path(directory) / "records.sqlite")
    ) as db:
        db.execute("CREATE TABLE records (id TEXT PRIMARY KEY, person TEXT NOT NULL, body TEXT NOT NULL)")
        db.execute("CREATE INDEX by_person ON records(person)")
        with path.open("rb") as stream:
            for n in range(1, sum(MAIN_COUNTS.values()) + 2):
                line = stream.readline(16385)
                if not line:
                    break
                if len(line) > 16384 or n > sum(MAIN_COUNTS.values()):
                    raise ValueError("Main input exceeds the bounded publication contract.")
                digest.update(line)
                row = json.loads(line)
                try:
                    db.execute("INSERT INTO records VALUES (?,?,?)",
                               (row["record_id"], row["person_id"], line.decode("utf-8")))
                except sqlite3.IntegrityError as exc:
                    raise ValueError(f"Duplicate or invalid record identity at line {n}.") from exc
                counts[row["record_type"]] += 1
        if digest.hexdigest() != MAIN_SHA256 or counts != MAIN_COUNTS:
            raise ValueError("Main file digest or record counts differ from the approved contract.")
        cursor = db.execute("SELECT person,body FROM records ORDER BY person,id")
        for person, group in groupby(cursor, key=lambda row: row[0]):
            rows = []
            for _, body in group:
                if len(rows) == 64:
                    raise ValueError(f"Too many records for {person}.")
                rows.append(json.loads(body))
            validate(rows, config, mapping, require_cohort=False)
            profile, = (r for r in rows if r["record_type"] == "student_profile")
            programs[profile["program_id"]] += 1
        if programs != config["program_quotas"]:
            raise ValueError("Main program quotas changed.")
        yield db


def _main_batches(db):
    cursor = db.execute("SELECT id,body FROM records ORDER BY id")
    while batch := cursor.fetchmany(200):
        yield {id: json.loads(body) for id, body in batch}


def _verify_main(client, index, db, *, mapping=None, count_expected=None):
    count = _body(client.count(index=index))
    if count["_shards"]["failed"] or count["count"] != (count_expected or sum(MAIN_COUNTS.values())):
        raise RuntimeError("Main index count differs from the approved contract.")
    if _body(client.indices.get_mapping(index=index))[index]["mappings"] != (mapping or outcomes_mapping()):
        raise RuntimeError("Main index mapping differs from the strict contract.")
    for expected in _main_batches(db):
        docs = _body(client.mget(index=index, ids=list(expected)))["docs"]
        if (len(docs) != len(expected) or any(
                not h.get("found") or h["_index"] != index for h in docs
            ) or json.dumps({h["_id"]: h["_source"] for h in docs}, sort_keys=True)
            != json.dumps(expected, sort_keys=True)):
            raise RuntimeError("Main staged readback differs from the approved file.")


def publish_completions(client, path, *, apply=False):
    with stage_main(path) as db, _PUBLISH_LOCK:
        input_index = MAIN_INDEX if apply else DATASET_ID
        rows, summary = from_live(client, input_index)
        repeat, _ = from_live(client, input_index)
        if not rows or rows != repeat:
            raise RuntimeError("Completion generation was empty or changed on repeat.")
        digest = hashlib.sha256("\n".join(map(dump, rows)).encode()).hexdigest()
        staging = f"{DATASET_ID}__v_completed_{digest[:16]}"
        result = dict(summary, digest=digest, staging=staging)
        if not apply:
            return dict(result, status="verified_dry_run")
        previous = _target(client)
        if previous not in {MAIN_INDEX, staging}:
            raise RuntimeError("Outcome alias is outside the reviewed lineage.")
        _verify_main(client, MAIN_INDEX, db)
        db.executemany("INSERT INTO records VALUES (?,?,?)",
                       ((r["record_id"], r["person_id"], dump(r)) for r in rows))
        total = sum(MAIN_COUNTS.values()) + len(rows)
        mapping = completion_mapping()
        if previous == staging:
            _verify_main(client, staging, db, mapping=mapping, count_expected=total)
            return dict(result, status="already_present", total=total)
        if not _body(client.indices.create(index=staging, mappings=mapping)).get("acknowledged"):
            raise RuntimeError("Completion staging creation was not acknowledged.")
        for batch in _main_batches(db):
            _flush_actions(client, [{"_index": staging, "_id": identity, "_op_type": "create", "_source": row}
                                    for identity, row in batch.items()])
        client.indices.refresh(index=staging)
        _verify_main(client, staging, db, mapping=mapping, count_expected=total)
        # Recheck the exact old snapshot with its original contract and the curriculum inputs.
        with stage_main(path) as old:
            _verify_main(client, MAIN_INDEX, old)
        final_rows, _ = from_live(client, MAIN_INDEX)
        if final_rows != rows or _target(client) != MAIN_INDEX:
            raise RuntimeError("Outcome alias or completion inputs drifted during staging.")
        update = _body(client.indices.update_aliases(actions=[
            {"remove": {"index": MAIN_INDEX, "alias": DATASET_ID, "must_exist": True}},
            {"add": {"index": staging, "alias": DATASET_ID, "is_write_index": False}},
        ]))
        if not update.get("acknowledged") or update.get("errors") or _target(client) != staging:
            raise RuntimeError("Completion promotion uncertain; inspect the alias before retry.")
        return dict(result, status="published", total=total)


def publish_academic_paths(client, path, *, apply=False):
    with stage_main(path) as db, _PUBLISH_LOCK:
        source = COMPLETION_INDEX if apply else DATASET_ID
        rows, summary = academic_from_live(client, source)
        repeat, _ = academic_from_live(client, source)
        if not rows or rows != repeat:
            raise RuntimeError("Academic path generation changed on repeat.")
        digest = hashlib.sha256("\n".join(map(dump, rows)).encode()).hexdigest()
        staging = f"{DATASET_ID}__v_academic_{digest[:16]}"
        result = dict(summary, digest=digest, staging=staging)
        if not apply:
            return dict(result, status="verified_dry_run")
        previous = _target(client)
        if previous not in {COMPLETION_INDEX, staging}:
            raise RuntimeError("Unexpected student outcomes alias target.")
        base, _ = from_live(client, MAIN_INDEX)
        if hashlib.sha256("\n".join(map(dump, base)).encode()).hexdigest() != COMPLETION_DIGEST:
            raise RuntimeError("Prior completion generation drifted.")
        db.executemany("INSERT INTO records VALUES (?,?,?)",
                       ((r["record_id"], r["person_id"], dump(r)) for r in base))
        old_count = sum(MAIN_COUNTS.values()) + len(base)
        _verify_main(client, COMPLETION_INDEX, db, mapping=completion_mapping(), count_expected=old_count)
        db.executemany("INSERT INTO records VALUES (?,?,?)",
                       ((r["record_id"], r["person_id"], dump(r)) for r in rows))
        mapping, total = academic_mapping(), old_count + len(rows)
        if previous == staging:
            _verify_main(client, staging, db, mapping=mapping, count_expected=total)
            return dict(result, status="already_present", total=total)
        if not _body(client.indices.create(index=staging, mappings=mapping)).get("acknowledged"):
            raise RuntimeError("Academic staging creation was not acknowledged.")
        for batch in _main_batches(db):
            _flush_actions(client, [{"_index": staging, "_id": identity, "_op_type": "create", "_source": row}
                                    for identity,row in batch.items()])
        client.indices.refresh(index=staging)
        _verify_main(client, staging, db, mapping=mapping, count_expected=total)
        with stage_main(path) as original:
            original.executemany("INSERT INTO records VALUES (?,?,?)",
                                 ((r["record_id"], r["person_id"], dump(r)) for r in base))
            _verify_main(client, COMPLETION_INDEX, original, mapping=completion_mapping(), count_expected=old_count)
        final, _ = academic_from_live(client, COMPLETION_INDEX)
        if final != rows or _target(client) != previous:
            raise RuntimeError("Academic path inputs or alias drifted during staging.")
        update = _body(client.indices.update_aliases(actions=[
            {"remove": {"index": previous, "alias": DATASET_ID, "must_exist": True}},
            {"add": {"index": staging, "alias": DATASET_ID, "is_write_index": False}},
        ]))
        if not update.get("acknowledged") or update.get("errors") or _target(client) != staging:
            raise RuntimeError("Academic path promotion uncertain; inspect alias before retry.")
        return dict(result, status="published", total=total)


def _pilot_expected():
    rows = list(generate(load_config()))
    raw = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows).encode()
    if hashlib.sha256(raw).hexdigest() != PILOT_SHA256:
        raise RuntimeError("The original pilot cannot be reproduced.")
    return {r["record_id"]: r for r in rows}


def publish_main(client, path):
    with stage_main(path) as db, _PUBLISH_LOCK:
        staging = f"{DATASET_ID}__v_{MAIN_SHA256[:16]}"
        previous = _target(client)
        records = sum(MAIN_COUNTS.values())
        if previous == staging:
            _verify_main(client, staging, db)
            return {"status": "already_present", "index": staging, "records": records}
        if previous != PILOT_INDEX:
            raise RuntimeError("The active alias is not on the verified pilot backing index.")
        pilot = _pilot_expected()
        _verify(client, previous, pilot)
        if not _body(client.indices.create(index=staging, mappings=outcomes_mapping())).get("acknowledged"):
            raise RuntimeError("Main staging creation was not acknowledged.")
        for batch in _main_batches(db):
            _flush_actions(client, [{"_index": staging, "_id": id, "_op_type": "create",
                                     "_source": row} for id,row in batch.items()])
        client.indices.refresh(index=staging)
        _verify_main(client, staging, db)
        _verify(client, previous, pilot)
        if _target(client) != previous:
            raise RuntimeError("The verified pilot alias drifted during staging.")
        result = _body(client.indices.update_aliases(actions=[
            {"remove": {"index": previous, "alias": DATASET_ID, "must_exist": True}},
            {"add": {"index": staging, "alias": DATASET_ID, "is_write_index": False}},
        ]))
        if not result.get("acknowledged") or result.get("errors") or _target(client) != staging:
            raise RuntimeError("Main promotion response uncertain; inspect the alias before retry.")
        return {"status": "published", "index": staging, "records": records}


def load_pilot(path):
    with path.open("rb") as stream:
        raw = stream.read(4 * 1024 * 1024 + 1)
    if len(raw) > 4 * 1024 * 1024 or hashlib.sha256(raw).hexdigest() != PILOT_SHA256:
        raise ValueError("File does not match the approved pilot SHA-256.")
    rows = [json.loads(line) for line in raw.splitlines()]
    validate(rows, load_config(), outcomes_mapping())
    if Counter(r["record_type"] for r in rows) != COUNTS:
        raise ValueError("Pilot record counts changed.")
    return rows


def _target(client):
    if not client.indices.exists_alias(name=DATASET_ID):
        if client.indices.exists(index=DATASET_ID):
            raise RuntimeError("The destination is a concrete index.")
        return None
    targets = _body(client.indices.get_alias(name=DATASET_ID))
    if len(targets) != 1:
        raise RuntimeError("The pilot alias must have one backing index.")
    index, metadata = next(iter(targets.items()))
    if metadata["aliases"][DATASET_ID] != {"is_write_index": False}:
        raise RuntimeError("Unexpected pilot alias options.")
    return index


def _verify(client, index, expected):
    actual = {}
    for hit in scan(client, index=index, size=200, allow_partial_search_results=False):
        if hit["_index"] != index or hit["_id"] in actual or hit["_id"] not in expected:
            raise RuntimeError("Unexpected staged index or document ID.")
        actual[hit["_id"]] = hit["_source"]
    if json.dumps(actual, sort_keys=True) != json.dumps(expected, sort_keys=True):
        raise RuntimeError("Pilot readback differs from the verified file.")
    mapping = _body(client.indices.get_mapping(index=index))[index]["mappings"]
    if mapping != outcomes_mapping():
        raise RuntimeError("Pilot mapping differs from the proposed strict mapping.")


def publish_pilot(client, path):
    rows = load_pilot(path)
    expected = {r["record_id"]: r for r in rows}
    staging = f"{DATASET_ID}__v_{PILOT_SHA256[:16]}"
    with _PUBLISH_LOCK:
        previous = _target(client)
        if previous:
            _verify(client, previous, expected)
            return {"status": "already_present", "index": previous, "records": len(rows)}
        result = _body(client.indices.create(index=staging, mappings=outcomes_mapping()))
        if not result.get("acknowledged"):
            raise RuntimeError("Pilot staging creation was not acknowledged.")
        for start in range(0, len(rows), 200):
            _flush_actions(client, [{"_index": staging, "_id": r["record_id"],
                                     "_op_type": "create", "_source": r}
                                    for r in rows[start:start + 200]])
        client.indices.refresh(index=staging)
        _verify(client, staging, expected)
        if _target(client) is not None:
            raise RuntimeError("Pilot alias appeared during staging.")
        result = _body(client.indices.update_aliases(actions=[
            {"add": {"index": staging, "alias": DATASET_ID, "is_write_index": False}}
        ]))
        if not result.get("acknowledged") or result.get("errors") or _target(client) != staging:
            raise RuntimeError("Pilot promotion response uncertain; inspect the alias before retry.")
        return {"status": "published", "index": staging, "records": len(rows)}


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("pilot", type=Path, nargs="?")
    parser.add_argument("--main", action="store_true", help="Select the exact approved main file contract")
    parser.add_argument("--completions", action="store_true", help="Extend the verified main snapshot")
    parser.add_argument("--academic-paths", action="store_true", help="Extend the verified completed-course snapshot")
    parser.add_argument("--academic-v2", action="store_true", help="Extend the pinned academic-path snapshot")
    parser.add_argument("--publish", action="store_true", help="Execute only after separate live approval")
    args = parser.parse_args()
    if args.academic_v2:
        from config import get_elasticsearch_client

        with get_elasticsearch_client() as client:
            print(json.dumps(publish_academic_v2(client,apply=args.publish)))
        return
    if args.pilot is None:
        parser.error("This publication mode requires the approved input file.")
    if args.completions or args.academic_paths:
        from config import get_elasticsearch_client

        with get_elasticsearch_client() as client:
            publisher = publish_academic_paths if args.academic_paths else publish_completions
            print(json.dumps(publisher(client, args.pilot, apply=args.publish)))
        return
    if not args.publish:
        if args.main:
            with stage_main(args.pilot):
                print(json.dumps({"sha256": MAIN_SHA256, "batch": MAIN_BATCH, "counts": MAIN_COUNTS}))
            return
        rows = load_pilot(args.pilot)
        print(json.dumps({"sha256": PILOT_SHA256, "counts": dict(Counter(r["record_type"] for r in rows))}))
        return
    from config import get_elasticsearch_client

    with get_elasticsearch_client() as client:
        print(json.dumps((publish_main if args.main else publish_pilot)(client, args.pilot)))


if __name__ == "__main__":
    main()
