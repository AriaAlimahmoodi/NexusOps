"""Read-only integration checks for public semantic relationship execution."""
import argparse
from collections import Counter
import json
from uuid import uuid4

from scripts.verify_nexusops_v1_phase3 import _reader
from tools.adapters.elasticsearch_adapter import ElasticsearchAdapter
from tools.agent.semantic_execution import SemanticExecution
from tools.analytical_access import AnalyticalAccess, ReadRequest
from tools.analytics_engine.models import FilterCondition, FilterOperator
from tools.computational_engine.skill_ids import ALIASES, canonical
from tools.conversation_semantics import GroundedEntity, SemanticRequest, ValidatedGoal
from tools.dataset_registry import get_operational_alias
from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID as MARKET
from tools.semantic_relationships import CATALOG, EVIDENCE, SKILL_CROSSWALK, get_relationship


def verify(client):
    calls = 0

    def query(dataset, clauses, fields=(), size=0):
        nonlocal calls
        calls += 1
        classification = "synthetic" if dataset == MARKET else "real"
        response = client.search(index=get_operational_alias(dataset),
                                 query={"bool": {"filter": [
                                     {"term": {"data_classification": classification}}, *clauses]}},
                                 source=list(fields), size=size, track_total_hits=True,
                                 timeout="6s", allow_partial_search_results=False)
        if (response.get("timed_out") or response["_shards"]["failed"]
                or response["hits"]["total"]["relation"] != "eq"):
            raise RuntimeError("Independent read incomplete.")
        return response["hits"]

    def term(field, value):
        return {"term": {field: value}}

    def eq(field, value):
        return FilterCondition(field, FilterOperator.EQ, value)

    def exact_keys(hits):
        return {(row["_source"]["program_id"], row["_source"]["course_id"])
                for row in hits["hits"]
                if row["_source"].get("program_id") and row["_source"].get("course_id")}

    approved = [term("review_status", "approved"), term("term_status", "explicit_textual_mention")]
    # Independent expected skill-side evidence uses the approved crosswalk and
    # exact indexed values, but no RelationshipAccess or adapter translation.
    witness_keys, market_skill = next((keys, target) for keys, target in SKILL_CROSSWALK if target == "python")
    aliases = {name for name, target in ALIASES.items() if target == market_skill}
    witness_labels = sorted(set(witness_keys) | {market_skill} | aliases)
    market_labels = sorted({market_skill} | aliases)
    evidence = query(EVIDENCE, [*approved, {"terms": {"skill_id": witness_labels}}],
                     ("program_id", "course_id"), 500)
    if evidence["total"]["value"] != len(evidence["hits"]):
        raise RuntimeError("Independent evidence exceeds the bounded sample.")
    catalog = query(CATALOG, [], ("program_id", "course_id"), 500)
    if catalog["total"]["value"] != len(catalog["hits"]):
        raise RuntimeError("Independent catalog exceeds the bounded sample.")
    memberships = Counter((row["_source"].get("program_id"), row["_source"].get("course_id"))
                          for row in catalog["hits"])
    valid_keys = {key for key in exact_keys(evidence) if memberships[key] == 1}
    if not valid_keys:
        raise RuntimeError("No independently verified Python course witness.")
    program, course = sorted(valid_keys)[0]
    course_evidence = query(EVIDENCE, [term("review_status", "approved"), term("program_id", program),
                                      term("course_id", course)], ("skill_id", "term_status"), 500)
    if course_evidence["total"]["value"] != len(course_evidence["hits"]):
        raise RuntimeError("Independent course evidence exceeds the bounded sample.")
    expected_skills = sorted({canonical(row["_source"]["skill_id"]) for row in course_evidence["hits"]
                              if row["_source"].get("term_status") == "explicit_textual_mention"
                              and row["_source"].get("skill_id")})
    expected_postings = query(MARKET, [{"terms": {"skills": market_labels}}])["total"]["value"]

    def goal(name, dataset, filters, entities=()):
        definition = get_relationship(name)
        return ValidatedGoal("analysis", "relationship", dataset, "real", read=ReadRequest(
            dataset, "count", filters=filters, limit=25), entities=entities,
            relationship=name, status="deferred", relationship_keys=tuple(
                (e.dataset, e.fields) for e in (definition.left, definition.right)))

    goals = (goal("course_witness", CATALOG, (eq("program_id", program), eq("course_id", course))),
             goal("witness_market_skill", EVIDENCE, (eq("skill_id", market_skill),),
                  (GroundedEntity(market_skill, market_skill, EVIDENCE, "skill_id", "independent-smoke"),)))
    semantic = SemanticRequest("1.0", uuid4().hex, uuid4().hex, "en", ("analysis",), "deferred",
                               "operational", None, (), (), (), (), (), (), resolved_goals=goals)
    result = SemanticExecution(AnalyticalAccess(ElasticsearchAdapter(client))).execute(semantic)
    if not result.complete or len(result.steps) != 2:
        raise RuntimeError(f"Relationship execution incomplete: {result.status} {result.issues}")
    course_result, skill_result = (step.read for step in result.steps)
    row, = course_result.data["rows"]
    skill, = skill_result.data["rows"]
    cases = [
        dict(relationship="course_witness", key=[program, course],
             expected=expected_skills, observed=row["documented_skills"],
             exact=tuple(row["key"]) == (program, course) and row["documented_skills"] == expected_skills,
             trace_id=course_result.trace_id),
        dict(relationship="witness_market_skill", skill=market_skill,
             expected={"documented_courses": len(valid_keys), "matching_postings": expected_postings},
             observed={"documented_courses": skill["documented_courses"], "matching_postings": skill["matching_postings"]},
             exact=set(map(tuple, skill["documented_course_keys"])) == valid_keys
             and skill["matching_postings"] == expected_postings
             and skill_result.provenance["left"]["classification"] == "real"
             and skill_result.provenance["right"]["classification"] == "synthetic",
             trace_id=skill_result.trace_id),
    ]
    return dict(status="passed" if all(case["exact"] for case in cases) else "failed",
                execution_trace=result.trace_id, backend_requests=result.requests,
                independent_requests=calls, cases=cases)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--docker-reader", help="Existing NexusOps MCP container")
    args = parser.parse_args()
    with _reader(args.docker_reader) as client:
        report = verify(client)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit(0 if report["status"] == "passed" else 1)
