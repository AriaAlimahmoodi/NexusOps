"""Read-only cross-checks for the existing synthetic student outcome calculators."""
import argparse
from collections import Counter
import json

from elasticsearch.helpers import scan

from scripts.verify_nexusops_v1_phase3 import _reader
from tools.dataset_registry import get_operational_alias
from tools.persian_ui.student_outcomes_chat import _employment, _feedback, _status
from tools.semantic_relationships import CATALOG, OUTCOMES


def term(field, value):
    return {"term": {field: value}}


def rows(client, dataset, fields, *filters):
    alias = get_operational_alias(dataset)
    query = {"bool": {"filter": list(filters)}}
    count = client.search(index=alias, query=query, size=0, track_total_hits=True,
                          allow_partial_search_results=False)
    hits = count["hits"]["total"]
    if count["timed_out"] or count["_shards"]["failed"] or hits["relation"] != "eq":
        raise RuntimeError("Independent count was incomplete.")
    records = [hit["_source"] for hit in scan(
        client, index=alias, query={"query": query, "_source": fields},
        allow_partial_search_results=False, raise_on_error=True,
    )]
    if len(records) != hits["value"]:
        raise RuntimeError("Independent scan did not reconcile to the exact count.")
    return records


def latest(records):
    ordered = sorted(records, key=lambda row: (row["observed_on"], row["record_id"]), reverse=True)
    by_person = {}
    for row in ordered:
        by_person.setdefault(row["person_id"], row)
    return by_person.values()


def verify(client, as_of, course, year):
    synthetic = term("data_classification", "synthetic")
    identity = ["person_id", "record_id", "observed_on"]
    statuses = latest(rows(client, OUTCOMES, [*identity, "degree", "status"], synthetic,
                           term("record_type", "student_status"),
                           {"range": {"observed_on": {"lte": as_of}}}))
    expected_status = Counter((row["degree"], row["status"]) for row in statuses)
    status = _status(client, as_of)["evidence"]
    actual_status = {(degree, state): count for degree, states in status["degree_status"].items()
                     for state, count in states.items()}

    memberships = rows(client, CATALOG, ["program_id"], term("record_type", "course_membership"),
                       term("course_id", course))
    if len(memberships) != 1:
        raise ValueError("Select a unique course membership.")
    program = memberships[0]["program_id"]
    feedback = latest(rows(client, OUTCOMES, [*identity, "satisfaction_score"], synthetic,
                           term("record_type", "course_feedback"), term("program_id", program),
                           term("course_id", course)))
    mean = round(sum(row["satisfaction_score"] for row in feedback) / len(feedback), 4) if feedback else None
    satisfaction = _feedback(client, course)["evidence"]

    followups = rows(client, OUTCOMES, ["person_id", "horizon_months", "first_job_state"], synthetic,
                     term("record_type", "graduate_outcome"),
                     {"range": {"graduated_on": {"gte": year + "-01-01", "lte": year + "-12-31"}}},
                     {"terms": {"horizon_months": [0, 6, 12]}})
    identities = {(row["person_id"], row["horizon_months"]) for row in followups}
    baseline = {person for person, horizon in identities if horizon == 0}
    if len(identities) != len(followups) or any(person not in baseline for person, _ in identities):
        raise RuntimeError("Unreconciled graduate cohort identities.")
    employment = _employment(client, year)["evidence"]
    counts_ok, rates_ok = True, True
    for horizon in (6, 12):
        counts = Counter(row["first_job_state"] for row in followups if row["horizon_months"] == horizon)
        employed, no_job, missing = (counts[state] for state in
                                     ("job_observed", "no_job_observed", "missing_follow_up"))
        observed = employed + no_job
        eligible = sum(counts.values())
        expected = dict(eligible=eligible, observed=observed, employed=employed,
                        no_job_observed=no_job, missing=missing)
        counts_ok &= (eligible == observed + missing and employment["employment"][horizon] == expected
                      and employment["not_yet_eligible"][horizon] == len(baseline) - eligible)
        rate = round(100 * employed / observed, 2) if observed else None
        rates_ok &= employment["employment_rate_pct_among_observed"][horizon] == rate
    cases = {
        "distinct_people": sum(expected_status.values()) == status["distinct_people"]
                           and actual_status == expected_status,
        "mean_satisfaction_1_to_5": (satisfaction["program_id"], satisfaction["respondents"],
                                     satisfaction["mean_satisfaction_1_to_5"]) == (program, len(feedback), mean),
        "employment": counts_ok,
        "employment_rate_pct_among_observed": rates_ok,
    }
    return {"cases": cases, "status": status, "satisfaction": satisfaction, "employment": employment}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--docker-reader", required=True)
    parser.add_argument("--as-of", default="2024-12-31")
    parser.add_argument("--course", default="CSE-112")
    parser.add_argument("--cohort", default="2024")
    args = parser.parse_args()
    with _reader(args.docker_reader) as client:
        report = verify(client, args.as_of, args.course, args.cohort)
    print(json.dumps(report, indent=2))
    raise SystemExit(0 if all(report["cases"].values()) else 1)
