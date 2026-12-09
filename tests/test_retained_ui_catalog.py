import importlib
import sys
from types import ModuleType
from tools.dataset_registry import get_dataset_index

try:
    ui = importlib.import_module("tools.persian_ui.app")
except ModuleNotFoundError as exc:
    if exc.name != "tools.computational_engine.fpga_course_evidence":
        raise
    # Keep catalog coverage testable when this unrelated legacy pilot module
    # is absent from a partial checkout; the tested catalog route never calls it.
    plan_module = ModuleType("scripts.plan_phase19_migration")
    plan_module.load_reviews = lambda _path: {}
    plan_module.plan = lambda *_args, **_kwargs: []
    sys.modules["scripts.plan_phase19_migration"] = plan_module
    evidence_module = ModuleType("scripts.publish_phase19_evidence")
    evidence_module.REVIEW = ""
    evidence_module.publish = lambda *_args, **_kwargs: None
    evidence_module.records_from = lambda *_args, **_kwargs: []
    evidence_module.search = lambda *_args, **_kwargs: []
    sys.modules["scripts.publish_phase19_evidence"] = evidence_module
    sys.modules.pop("tools.persian_ui.app", None)
    ui = importlib.import_module("tools.persian_ui.app")


def test_ui_catalog_discovery_reads_real_registered_catalog(monkeypatch):
    calls = []
    rows = [
        {"program_id": "iran_national_computer_engineering_bsc", "course_id": "CSE-112",
         "course_name": "آزمایشگاه معماری کامپیوتر", "collection_batch": "national"},
        {"program_id": "University-of-Tehran-CmPE-BS-user-image-undated-excerpt",
         "course_id": "UTIMG-4-3", "course_name": "آزمایشگاه معماری کامپیوتر",
         "collection_batch": "tehran"},
    ]

    def fake_scan(client, *, index, query, allow_partial_search_results):
        calls.append((index, query, allow_partial_search_results))
        return [{"_source": row} for row in rows]

    monkeypatch.setattr(ui, "scan", fake_scan)
    result = ui.discover_courses(object(), "فهرست دروس")

    assert calls == [(
        get_dataset_index("curriculum_catalog", "real"),
        {"query": {"term": {"data_classification": "real"}}},
        False,
    )]
    assert {row["program_id"] for row in result["evidence"]["courses"]} == {
        "iran_national_computer_engineering_bsc",
        "University-of-Tehran-CmPE-BS-user-image-undated-excerpt",
    }
    assert "آزمایشگاه معماری کامپیوتر" in result["answer"]


def test_ui_default_elasticsearch_client_uses_retained_source_policy(monkeypatch):
    import config

    marker = object()
    monkeypatch.setattr(config, "get_serving_elasticsearch_client", lambda: marker)
    assert ui.elasticsearch_client() is marker
