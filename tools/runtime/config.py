from __future__ import annotations

import os
import logging
from typing import NotRequired, TypedDict

from dotenv import load_dotenv
from elasticsearch import Elasticsearch

from tools.runtime.elasticsearch_hosts import elasticsearch_hosts

load_dotenv()

logger = logging.getLogger("nexusops.elasticsearch")


class _TLSOptions(TypedDict):
    ca_certs: NotRequired[str]

ELASTICSEARCH_URL = os.getenv(
    "ELASTICSEARCH_URL",
    "https://127.0.0.1:9200",
)

ELASTICSEARCH_USERNAME = os.getenv(
    "ELASTICSEARCH_USERNAME",
    "elastic",
)

ELASTICSEARCH_CA_CERTS = os.getenv("ELASTICSEARCH_CA_CERTS") or None

ELASTICSEARCH_REQUEST_TIMEOUT = float(
    os.getenv("ELASTICSEARCH_REQUEST_TIMEOUT", "15")
)
ELASTICSEARCH_MAX_RETRIES = int(
    os.getenv("ELASTICSEARCH_MAX_RETRIES", "2")
)
ELASTICSEARCH_RETRY_ON_TIMEOUT = (
    os.getenv("ELASTICSEARCH_RETRY_ON_TIMEOUT", "true").casefold()
    in {"1", "true", "yes", "on"}
)
ELASTICSEARCH_VERIFY_CERTS = (
    os.getenv("ELASTICSEARCH_VERIFY_CERTS", "false").casefold()
    in {"1", "true", "yes", "on"}
)

if ELASTICSEARCH_REQUEST_TIMEOUT <= 0:
    raise ValueError("ELASTICSEARCH_REQUEST_TIMEOUT must be positive.")

if ELASTICSEARCH_MAX_RETRIES < 0:
    raise ValueError("ELASTICSEARCH_MAX_RETRIES cannot be negative.")


class ServingElasticsearch(Elasticsearch):
    _EXCLUDED_GRADUATE_PAGE_SIZE = 1000

    @staticmethod
    def _index_targets_course_graduate_links(index):
        if isinstance(index, str):
            indexes = [index]
        elif isinstance(index, (list, tuple, set)):
            indexes = list(index)
        else:
            return []
        return [
            item for item in indexes
            if isinstance(item, str)
            and "course_graduate_records" in item.casefold()
            and "real" not in item.casefold()
        ]

    def _course_graduate_backing_indexes(self, targets):
        backings = set()
        for target in targets:
            try:
                aliases = self.indices.get_alias(index=target)
            except Exception:
                # A verified concrete index can be addressed directly; aliases
                # must resolve successfully so a serving query cannot bypass it.
                if target.startswith("course_graduate_records") and "__" in target:
                    backings.add(target)
                    continue
                raise
            backings.update(aliases)
        return sorted(backings)

    def _excluded_synthetic_graduate_ids(self):
        from tools.retained_sources import EXCLUDED_PROGRAMS

        ids = []
        search_after = None
        total_hits = None
        while True:
            request = {
                "index": "university_graduates",
                "size": self._EXCLUDED_GRADUATE_PAGE_SIZE,
                "track_total_hits": True,
                "sort": [{"graduate_id": "asc"}],
                "_source": ["graduate_id"],
                "query": {"terms": {"program_id": sorted(EXCLUDED_PROGRAMS)}},
            }
            if search_after is not None:
                request["search_after"] = search_after
            response = super().search(**request)
            if response.get("timed_out"):
                raise RuntimeError("Timed out resolving excluded graduate lineage.")
            hit_page = response.get("hits", {})
            reported = hit_page.get("total", 0)
            reported = reported.get("value", 0) if isinstance(reported, dict) else reported
            if not isinstance(reported, int):
                raise RuntimeError("Graduate lineage lookup returned an invalid total.")
            if total_hits is None:
                total_hits = reported
            elif reported != total_hits:
                raise RuntimeError("Graduate lineage changed during serving-query preparation.")
            hits = hit_page.get("hits", [])
            for hit in hits:
                graduate_id = (hit.get("_source") or {}).get("graduate_id")
                if not isinstance(graduate_id, str) or not graduate_id:
                    raise RuntimeError("Excluded graduate record lacks graduate_id.")
                ids.append(graduate_id)
            if len(hits) < self._EXCLUDED_GRADUATE_PAGE_SIZE:
                if len(ids) != total_hits:
                    raise RuntimeError("Graduate lineage lookup returned an incomplete result set.")
                break
            last_sort = hits[-1].get("sort")
            if not isinstance(last_sort, list) or not last_sort:
                raise RuntimeError("Graduate lineage pagination returned no sort key.")
            search_after = last_sort
        if len(ids) > 50000:
            raise RuntimeError("Excluded graduate lineage exceeds the safe terms limit.")
        return sorted(set(ids))

    def _retained_serving_query(self, query, index, *, scoring=False):
        from tools.retained_sources import retained_query

        if type(scoring) is not bool:
            raise ValueError("scoring must be boolean.")
        effective = retained_query(query, scoring=scoring)
        targets = self._index_targets_course_graduate_links(index)
        if not targets:
            return effective
        backings = self._course_graduate_backing_indexes(targets)
        if not backings:
            raise RuntimeError("Synthetic course-graduate alias has no verified backing index.")
        graduate_ids = self._excluded_synthetic_graduate_ids()
        if graduate_ids:
            effective["bool"]["must_not"].append({"bool": {"filter": [
                {"terms": {"graduate_id": graduate_ids}},
                {"terms": {"_index": backings}},
            ]}})
        return effective

    def search(self, *, query=None, body=None, _nexusops_scoring=False, **kwargs):
        index = kwargs.get("index")
        if type(_nexusops_scoring) is not bool:
            raise ValueError("Internal scoring option must be boolean.")
        if body is not None:
            body = {**body, "query": self._retained_serving_query(
                query if query is not None else body.get("query"), index,
                scoring=_nexusops_scoring,
            )}
            return super().search(body=body, **kwargs)
        return super().search(
            query=self._retained_serving_query(query, index, scoring=_nexusops_scoring), **kwargs,
        )

    def count(self, *, query=None, body=None, **kwargs):
        index = kwargs.get("index")
        if body is not None:
            body = {**body, "query": self._retained_serving_query(
                query if query is not None else body.get("query"), index
            )}
            return super().count(body=body, **kwargs)
        return super().count(query=self._retained_serving_query(query, index), **kwargs)


def get_serving_elasticsearch_client() -> Elasticsearch:
    return get_elasticsearch_client(client_type=ServingElasticsearch)


def get_elasticsearch_client(*, client_type=Elasticsearch) -> Elasticsearch:
    """
    Create an isolated Elasticsearch client for one operation.

    Analytics and search operations are read-only, so bounded retries for
    transient transport failures and overload responses are safe.
    Callers remain responsible for closing the returned client.
    """
    # Importing parsing, review and routing modules does not require a live
    # database. Every actual client creation must still fail closed.
    password = os.getenv("ELASTICSEARCH_PASSWORD")
    if not password or not password.strip():
        raise RuntimeError("ELASTICSEARCH_PASSWORD is missing from the environment.")
    tls_options: _TLSOptions = {}
    if ELASTICSEARCH_CA_CERTS:
        tls_options["ca_certs"] = ELASTICSEARCH_CA_CERTS
    return client_type(
        elasticsearch_hosts(ELASTICSEARCH_URL, verify_certs=ELASTICSEARCH_VERIFY_CERTS),
        basic_auth=(
            ELASTICSEARCH_USERNAME,
            password,
        ),
        verify_certs=ELASTICSEARCH_VERIFY_CERTS,
        **tls_options,
        request_timeout=ELASTICSEARCH_REQUEST_TIMEOUT,
        max_retries=ELASTICSEARCH_MAX_RETRIES,
        retry_on_timeout=ELASTICSEARCH_RETRY_ON_TIMEOUT,
        retry_on_status=(429, 502, 503, 504),
    )
