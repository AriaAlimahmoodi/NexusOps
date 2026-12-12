"""Local student identity lookup. The server supplies the authorization policy."""
from collections.abc import Callable
from dataclasses import dataclass
import re

from tools.analytical_access import AnalyticalAccess, ReadRequest
from tools.analytics_engine.models import FilterCondition, FilterOperator
from tools.semantic_relationships import OUTCOMES, get_relationship


@dataclass(frozen=True)
class StudentIdentityResult:
    status: str
    person_id: str | None = None
    episode_id: str | None = None


class StudentIdentityAccess:
    def __init__(self, reader: AnalyticalAccess, allowed: Callable[[str, str, str | None], bool]):
        self.reader = reader
        self.allowed = allowed

    def resolve(self, owner: str | None, person_id: str, episode_id: str | None = None) -> StudentIdentityResult:
        """Check authenticated owner and explicit subject authorization before any read."""
        identifiers = (person_id,) if episode_id is None else (person_id, episode_id)
        if any(not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9:_.-]{0,127}", value)
               for value in identifiers):
            return StudentIdentityResult("invalid")
        if not owner or not self.allowed(owner, person_id, episode_id):
            return StudentIdentityResult("unauthorized")
        if episode_id is None:
            relation = get_relationship("profile_status_person")
            anchor = relation.left
        else:
            relation = get_relationship("episode_prior_path")
            anchor = relation.right
        filters = tuple(FilterCondition(field, FilterOperator.EQ, value)
                        for field, value in zip(anchor.fields, identifiers, strict=True))
        result = self.reader.execute(ReadRequest(OUTCOMES, "count", record_type=anchor.record_type, filters=filters))
        if result.status != "success" or not result.complete:
            return StudentIdentityResult("unavailable")
        total = result.data.get("total_documents")
        if type(total) is not int or total < 0:
            return StudentIdentityResult("unavailable")
        if total != 1:
            return StudentIdentityResult("ambiguous" if total > 1 else "unknown")
        return StudentIdentityResult("resolved", person_id, episode_id)
