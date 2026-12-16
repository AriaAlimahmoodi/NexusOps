"""Bounded execution of the accepted Phase 2 relationship registry."""

from collections import defaultdict
from dataclasses import dataclass
from time import monotonic
from uuid import uuid4

from tools.analytical_access import (
    AnalyticalAccess, ReadBudget, ReadRequest, ReadResult, _contract, _plan, _scalar,
)
from tools.analytics_engine.models import FilterCondition, FilterGroup, FilterLogic, FilterOperator
from tools.computational_engine.skill_ids import ALIASES, canonical
from tools.dataset_registry import get_operational_contract
from tools.datasets.dynamic_contract_store import (
    DynamicDatasetRegistryConflict,
    DynamicDatasetRegistryError,
)
from tools.semantic_relationships import SKILL_CROSSWALK, get_relationship, relationship_key

BATCH_KEYS = 25
MAX_MATCHES = 2500


@dataclass(frozen=True)
class RelationshipRequest:
    name: str
    filters: tuple = ()
    fields: tuple[str, ...] = ()
    related_fields: tuple[str, ...] = ()
    limit: int = 100
    offset: int = 0
    as_of: str | None = None
    skills: tuple[str, ...] = ()
    anchor: str = "left"
    expected_version: str | None = None
    anchor_dataset: str | None = None


def _condition(field, value, operator=FilterOperator.EQ):
    return FilterCondition(field, operator, value)


def _group(logic, filters):
    return FilterGroup(logic, tuple(filters))


def _lookup_filter(endpoint, keys):
    if len(endpoint.fields) == 1:
        return _condition(endpoint.fields[0], [key[0] for key in keys], FilterOperator.IN)
    return _group(FilterLogic.OR, (
        _group(FilterLogic.AND, (_condition(name, value) for name, value in zip(endpoint.fields, key)))
        for key in keys
    ))


def _projection(endpoint, projection, extra=(), *, client=None):
    contract = get_operational_contract(endpoint.dataset, client=client)
    provenance = tuple(name for name in contract["provenance_fields"] if name in contract["fields"])
    record_type = ("record_type",) if contract["physical_record_type_field"] else ()
    return tuple(dict.fromkeys((*endpoint.fields, *record_type, *provenance, *extra, *projection)))


class RelationshipFailure(Exception):
    def __init__(self, code, message, *, status="failed", diagnostics=None):
        super().__init__(message)
        self.code, self.status = code, status
        self.diagnostics = diagnostics or {}


class RelationshipAccess:
    def __init__(self, access=None):
        self._owns_access = access is None
        self.access = access if access is not None else AnalyticalAccess()

    def close(self):
        if self._owns_access:
            self.access.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def execute(self, request: RelationshipRequest, *, budget: ReadBudget | None = None) -> ReadResult:
        started, trace = monotonic(), uuid4().hex
        budget = budget if budget is not None else ReadBudget()
        name = request.name if isinstance(request, RelationshipRequest) and isinstance(request.name, str) else None
        status, data, diagnostics, error, provenance, limitations = "success", {}, {}, None, {}, ()
        client = getattr(getattr(self.access, "adapter", None), "client", None)
        guard = None
        try:
            if name is None:
                raise ValueError("Provide a structured relationship request.")
            relationship = get_relationship(name, client=client)
            if (request.anchor not in ("left", "right")
                    or (request.anchor == "right" and name != "episode_component" and not relationship.dynamic)):
                raise ValueError("This relationship does not support the requested entry endpoint.")
            if request.expected_version is not None and (
                not relationship.dynamic or relationship.contract_version != request.expected_version
            ):
                raise ValueError("The requested dynamic relationship version is not active.")
            if request.anchor_dataset is not None and getattr(relationship, request.anchor).dataset != request.anchor_dataset:
                raise ValueError("The requested dataset is not the relationship anchor.")
            if request.expected_version is not None:
                from tools.conversation_semantics import PROTECTED_IDENTITY_FIELDS

                for endpoint in (relationship.left, relationship.right):
                    projected = _projection(endpoint, (), client=client)
                    if PROTECTED_IDENTITY_FIELDS.intersection(projected):
                        raise ValueError("Protected fields are unavailable through the versioned relationship interface.")
            if any(not isinstance(value, tuple) for value in (request.filters, request.fields, request.related_fields, request.skills)):
                raise ValueError("Relationship inputs must use structured tuples.")
            provenance = {
                side: self._describe(getattr(relationship, side), client=client)
                for side in ("left", "right")
            }
            limitations = (relationship.qualification, relationship.unmatched)
            if relationship.dynamic:
                guard = (relationship.relationship_id, relationship.contract_version,
                         relationship.contract_digest, client)
            if name == "witness_market_skill" and not relationship.dynamic:
                provenance["catalog"] = self._describe(get_relationship("course_witness").left)
                data, diagnostics = self._skills(request, relationship, budget, trace)
            else:
                data, diagnostics = self._join(request, relationship, budget, trace, guard=guard, client=client)
        except (ValueError, TypeError) as exc:
            status, error = "invalid", {"code": "invalid_request", "message": str(exc)}
        except DynamicDatasetRegistryError as exc:
            status, error = "failed", {"code": "registry_contract", "message": str(exc)}
        except RelationshipFailure as exc:
            status, error = exc.status, {"code": exc.code, "message": str(exc)}
            diagnostics = exc.diagnostics
        anchor = provenance.get(request.anchor, {}) if name and isinstance(request.anchor, str) else {}
        return ReadResult(
            status, "relationship", anchor.get("dataset"), anchor.get("alias"), "operational",
            anchor.get("classification"),
            {side: detail["grain"] for side, detail in provenance.items()},
            "skills" if name == "witness_market_skill" else "anchor records", data,
            tuple(item.to_dict() for item in request.filters if isinstance(item, (FilterCondition, FilterGroup)))
            if name and isinstance(request.filters, tuple) else (),
            status == "success" and data.get("next") is None, provenance, (monotonic() - started) * 1000,
            trace, budget.requests, relationship=name, diagnostics=diagnostics, limitations=limitations, error=error,
        )

    @staticmethod
    def _describe(endpoint, *, client=None):
        contract = get_operational_contract(endpoint.dataset, client=client)
        grain = (contract.get("grain_description") if contract.get("dynamic_contract")
                 else contract["record_types"][endpoint.record_type])
        return {"dataset": endpoint.dataset, "alias": contract["alias"], "classification": contract["classification"],
                "grain": grain, "identity_fields": endpoint.fields}

    def _read(self, request, budget, trace, *, guard=None):
        if guard is not None:
            from tools.dataset_registry import verify_active_dynamic_relationship_target

            relationship_id, version, digest, client = guard
            try:
                verify_active_dynamic_relationship_target(
                    relationship_id, expected_version=version, expected_digest=digest, client=client,
                )
            except DynamicDatasetRegistryConflict as exc:
                raise RelationshipFailure("relationship_changed", "The active relationship changed during execution.") from exc
            except DynamicDatasetRegistryError as exc:
                raise RelationshipFailure("registry_contract", "The active relationship could not be verified.") from exc
            except Exception as exc:
                raise RelationshipFailure("registry_backend", "The relationship registry is unavailable.") from exc
        result = self.access._execute(request, budget, trace)
        if result.status != "success":
            raise RelationshipFailure(result.error["code"], result.error["message"], status=result.status)
        if result.data.get("window_exhausted"):
            raise RelationshipFailure("expansion_limit", "Relationship exceeded the bounded read window.")
        return result.data

    def _lookup(self, endpoint, keys, fields, filters, budget, trace, *, guard=None):
        records = []
        for start in range(0, len(keys), BATCH_KEYS):
            clause = _lookup_filter(endpoint, keys[start:start + BATCH_KEYS])
            batch = self._read(ReadRequest(endpoint.dataset, "select", record_type=endpoint.record_type,
                                           fields=fields, filters=(*filters, clause), limit=500),
                               budget, trace, guard=guard)
            if batch.get("next") is not None or len(records) + len(batch["records"]) > MAX_MATCHES:
                raise RelationshipFailure("expansion_limit", "Relationship exceeded the bounded match expansion.")
            records.extend(batch["records"])
        return records

    def _join(self, request, relationship, budget, trace, *, guard=None, client=None):
        anchor_side = request.anchor
        related_side = "right" if anchor_side == "left" else "left"
        left, right = getattr(relationship, anchor_side), getattr(relationship, related_side)
        if relationship.dynamic:
            unique_sides = {
                "left": relationship.cardinality in {"one_to_one", "one_to_many"},
                "right": relationship.cardinality in {"one_to_one", "many_to_one"},
            }
            unique_anchor = unique_sides[anchor_side]
            unique_related = unique_sides[related_side]
        else:
            unique_anchor = anchor_side == "left" and relationship.cardinality.startswith("one")
            unique_related = anchor_side == "right" or relationship.cardinality.endswith("one")
        if request.skills or (request.as_of is not None and request.name not in {"profile_status_person", "feedback_catalog_course"}):
            raise ValueError("Parameters are incompatible with this relationship.")
        left_filters, right_filters = request.filters, ()
        left_extra = ("degree_episode_id",) if request.name == "episode_prior_path" else ()
        right_extra = ()
        if request.name == "course_witness":
            right_filters = (_condition("review_status", "approved"),)
            right_extra = ("skill_id", "term_status", "source_phrase", "review_status")
        if request.name == "profile_status_person":
            _scalar(request.as_of, "date")
            right_filters = (_condition("observed_on", request.as_of, FilterOperator.LTE),)
            right_extra = ("observed_on", "record_id", "degree", "status")
        if request.name == "feedback_catalog_course":
            left_extra = ("observed_on", "record_id", "person_id", "satisfaction_score")
            if request.as_of is not None:
                _scalar(request.as_of, "date")
                left_filters = (*left_filters, _condition("observed_on", request.as_of, FilterOperator.LTE))
            if request.offset:
                raise ValueError("Feedback selection must fit in one bounded cohort.")
        left_fields = _projection(left, request.fields, left_extra, client=client)
        right_fields = _projection(right, request.related_fields, right_extra, client=client)
        left_query = ReadRequest(left.dataset, "select", record_type=left.record_type, fields=left_fields,
                                 filters=left_filters, limit=request.limit, offset=request.offset)
        right_check = ReadRequest(right.dataset, "select", record_type=right.record_type, fields=right_fields,
                                  filters=right_filters)
        _plan(right_check, _contract(right_check, client=client))
        selected = self._read(left_query, budget, trace, guard=guard)
        rows = selected["records"]
        if request.name == "feedback_catalog_course":
            if selected.get("next") is not None:
                raise RelationshipFailure("expansion_limit", "Feedback selection must fit in one bounded cohort.")
            rows = _latest(rows, ("program_id", "course_id", "person_id"))
        left_keys = [self._key(request.name, anchor_side, row, relationship=relationship, client=client) for row in rows]
        keys = sorted({key for key in left_keys if key is not None})
        if unique_anchor:
            # Check all selected keys in the base endpoint to detect duplicates outside the page.
            check = _projection(left, (), client=client)
            canonical_rows = self._lookup(left, keys, check, (), budget, trace, guard=guard)
            _require_unique(request.name, anchor_side, self._index(request.name, anchor_side, canonical_rows, relationship=relationship, client=client))
        related = self._lookup(right, keys, right_fields, right_filters, budget, trace, guard=guard)
        grouped = self._index(request.name, related_side, related, relationship=relationship, client=client)
        if unique_related:
            _require_unique(request.name, related_side, grouped)
        if request.name == "profile_status_person":
            grouped = {key: _latest(value, ("person_id",)) for key, value in grouped.items()}

        diagnostics = {"matched": 0, "unmatched": 0, "missing": 0, "ambiguous": 0, "matched_records": 0}
        results = []
        for row, key in zip(rows, left_keys):
            matches = grouped.get(key, [])
            state = "missing" if key is None else "matched" if matches else "unmatched"
            if request.name == "episode_prior_path" and key is not None and (
                not matches or row.get("degree_episode_id") == key[-1]
            ):
                if row.get("degree_episode_id") == key[-1]:
                    diagnostics["ambiguous"] += 1
                else:
                    diagnostics["unmatched"] += 1
                continue
            diagnostics[state] += 1
            diagnostics["matched_records"] += len(matches)
            if relationship.dynamic and state == "unmatched":
                if relationship.unmatched_policy == "fail":
                    raise RelationshipFailure("unmatched_endpoint", "Relationship contains an unmatched anchor.", diagnostics=diagnostics)
                if relationship.unmatched_policy == "exclude_anchor":
                    continue
            entry = {"key": key, "status": state, "record": row, "matches": matches}
            if request.name == "course_witness":
                entry["documented_skills"] = sorted({
                    canonical(match["skill_id"]) for match in matches
                    if match.get("term_status") == "explicit_textual_mention" and match.get("skill_id")
                })
            results.append(entry)
        if request.name == "episode_prior_path" and (diagnostics["unmatched"] or diagnostics["ambiguous"]):
            raise RelationshipFailure("invalid_prior_link", "Explicit prior episode is unresolved or self-referential.",
                                      diagnostics=diagnostics)
        return {"rows": results, "total_documents": selected["total_documents"], "next": selected.get("next")}, diagnostics

    @staticmethod
    def _key(name, side, row, *, relationship=None, client=None):
        relationship = relationship or get_relationship(name, client=client)
        endpoint = getattr(relationship, side)
        for field in endpoint.fields:
            value = row.get(field)
            if value is not None and (
                isinstance(value, bool)
                or not isinstance(value, (str, int))
                or (isinstance(value, str) and not value.strip())
            ):
                raise RelationshipFailure("malformed_key", "Endpoint returned a malformed relationship key.")
        if any(row.get(field) is None for field in endpoint.fields):
            if name == "episode_prior_path" and side == "left" and row.get("linked_prior_episode_id") is not None:
                raise RelationshipFailure("missing_key", "An explicit prior link lacks a valid person key.")
            return None
        if relationship.dynamic:
            return tuple(row.get(field) for field in endpoint.fields)
        try:
            return relationship_key(name, side, row, client=client)
        except ValueError as exc:
            raise RelationshipFailure("malformed_key", str(exc)) from None

    def _index(self, name, side, rows, *, relationship=None, client=None):
        result = defaultdict(list)
        for row in rows:
            key = self._key(name, side, row, relationship=relationship, client=client)
            if key is None:
                raise RelationshipFailure("missing_key", "A fetched relationship endpoint key was absent.")
            result[key].append(row)
        return result

    def _skills(self, request, relationship, budget, trace):
        if request.filters or request.fields or request.related_fields or request.offset or request.as_of is not None:
            raise ValueError("Skill comparison requires explicit skill IDs and no row-selection options.")
        if not 1 <= len(request.skills) <= 20 or request.limit != 100:
            raise ValueError("Select between one and twenty skills with the default comparison limit.")
        mappings = {}
        for label in request.skills:
            _scalar(label, "keyword")
            skill = canonical(label)
            witnesses, target = next(((ids, target) for ids, target in SKILL_CROSSWALK
                                      if skill in {canonical(x) for x in (*ids, target)}), ((skill,), skill))
            variants = {alias for alias, key in ALIASES.items() if key == target}
            if target in mappings:
                raise ValueError("Select distinct canonical skill identities.")
            mappings[target] = (set(witnesses) | {skill, target} | variants, {target} | variants)

        evidence, market = relationship.left, relationship.right
        all_witnesses = sorted(set().union(*(item[0] for item in mappings.values())))
        if len(all_witnesses) > 100:
            raise ValueError("Too many explicit witness aliases.")
        witnesses = self._read(ReadRequest(
            evidence.dataset, "group", record_type=evidence.record_type,
            keys=("program_id", "course_id", "skill_id"), limit=500,
            filters=(_condition("skill_id", all_witnesses, FilterOperator.IN),
                     _condition("review_status", "approved"), _condition("term_status", "explicit_textual_mention")),
        ), budget, trace)
        if witnesses.get("next") is not None:
            raise RelationshipFailure("expansion_limit", "Skill comparison exceeded the witness bucket limit.")
        catalog = get_relationship("course_witness").left
        candidates = set()
        missing = 0
        for bucket in witnesses["buckets"]:
            program, course, _ = bucket["key"]
            if not all(isinstance(value, str) and value.strip() for value in (program, course)):
                missing += bucket["documents"]
            else:
                candidates.add((program, course))
        memberships = self._lookup(catalog, sorted(candidates), _projection(catalog, ()), (), budget, trace)
        by_course = self._index("course_witness", "left", memberships)
        _require_unique("course_witness", "left", by_course)
        orphans = candidates - by_course.keys()
        counts = self._read(ReadRequest(
            market.dataset, "counts", record_type=market.record_type,
            facets=tuple((key, _condition("skills", sorted(variants), FilterOperator.IN))
                         for key, (_, variants) in mappings.items()),
        ), budget, trace)
        rows = []
        for skill, (labels, _) in mappings.items():
            supported = {bucket["key"][:2] for bucket in witnesses["buckets"]
                         if bucket["key"][2] in labels and bucket["key"][:2] in by_course}
            matching = counts["counts"][skill]
            rows.append({"skill_id": skill, "documented_course_keys": sorted(supported),
                         "documented_courses": len(supported), "matching_postings": matching,
                         "status": "matched" if supported and matching else "unmatched"})
        return {"rows": rows, "market_documents": counts["total_documents"]}, {
            "matched": sum(row["status"] == "matched" for row in rows),
            "unmatched": sum(row["status"] == "unmatched" for row in rows),
            "orphan_course_keys": len(orphans),
            "orphan_witnesses": sum(bucket["documents"] for bucket in witnesses["buckets"]
                                    if bucket["key"][:2] in orphans),
            "missing_witness_keys": missing,
        }


def _latest(rows, identity):
    selected = {}
    for row in rows:
        try:
            key = tuple(row[name] for name in identity)
            stamp = row["observed_on"], row["record_id"]
            _scalar(stamp[0], "date")
            _scalar(stamp[1], "keyword")
            if any(not isinstance(value, str) or not value.strip() for value in key):
                raise ValueError
        except (KeyError, ValueError):
            raise RelationshipFailure("malformed_key", "Latest selection lacks a valid identity or date.") from None
        old = selected.get(key)
        if old is None or stamp > (old["observed_on"], old["record_id"]):
            selected[key] = row
    return list(selected.values())


def _require_unique(name, side, groups):
    duplicates = sum(len(rows) > 1 for rows in groups.values())
    if duplicates:
        raise RelationshipFailure("ambiguous_key", f"Ambiguous {side} identity for {name}.",
                                  diagnostics={"ambiguous": duplicates})
