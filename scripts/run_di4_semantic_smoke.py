"""Smoke-test authenticated DI.4 semantic mapping through the real V1 gateway.

Uses only a synthetic one-row CSV, the existing owner credential mechanism,
and the existing V1 model gateway/quota schedule. It does not publish or
connect to Elasticsearch and prints only sanitized status metadata.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory



def gateway_preflight() -> dict[str, object]:
    """Report only safe readiness flags; never print credentials or paths."""
    from tools.agent.llm_settings import load_v1_settings, load_v1_fallback_settings
    from tools.agent.model_quota import QuotaSchedule

    primary_status = "unavailable"
    primary_credential_present = bool(os.getenv("GROQ_API_KEY", "").strip())
    try:
        primary = load_v1_settings("understanding")
    except Exception:
        pass
    else:
        primary_status = (
            "approved" if (primary.provider, primary.model)
            == ("groq", "qwen/qwen3.8-27b") else "unapproved"
        )
        primary_credential_present = bool(primary.api_key)

    try:
        fallback = load_v1_fallback_settings("understanding")
    except Exception:
        fallback_status = "unavailable"
    else:
        fallback_status = (
            "approved" if (fallback.provider, fallback.model)
            == ("ollama", "qwen3:8b") else "unapproved"
        )

    checkpoint = os.getenv("NEXUSOPS_V1_QUOTA_CHECKPOINT")
    if not checkpoint:
        quota_status = "checkpoint_not_configured"
        quota_delay = None
    else:
        checkpoint_path = Path(checkpoint)
        if not checkpoint_path.parent.is_dir():
            quota_status = "checkpoint_parent_missing"
            quota_delay = None
        elif not checkpoint_path.is_file():
            quota_status = "checkpoint_file_missing"
            quota_delay = None
        else:
            try:
                quota = QuotaSchedule(checkpoint_path)
                quota_delay = round(float(quota.delay), 1)
                quota_status = "hold" if quota_delay > 0 else "ready"
            except Exception:
                quota_status = "checkpoint_unreadable"
                quota_delay = None

    return {
        "primary_status": primary_status,
        "primary_credential_present": primary_credential_present,
        "fallback_status": fallback_status,
        "quota_status": quota_status,
        "quota_delay_seconds": quota_delay,
        "ready": (
            primary_status == "approved"
            and primary_credential_present
            and fallback_status == "approved"
            and quota_status == "ready"
        ),
    }


def main() -> int:
    repo_root = Path(__file__).resolve().parents[1]
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))
    preflight = gateway_preflight()
    if not preflight["ready"]:
        print(json.dumps({
            "status": "preflight_blocked",
            "preflight": preflight,
            "live_model_request_attempted": False,
        }, ensure_ascii=False, indent=2))
        return 2
    from fastapi.testclient import TestClient
    from tools.persian_ui.app import create_app

    payload = (
        b"program_id,course_id,term_status,skill_id,source_phrase\n"
        b"fixture-program,fixture-course,not_stated,fixture-skill,synthetic-only\n"
    )
    prior_state = os.environ.get("NEXUSOPS_UI_STATE_FILE")
    with TemporaryDirectory(prefix="nexusops-di4-live-", dir=Path.cwd()) as temp:
        os.environ["NEXUSOPS_UI_STATE_FILE"] = str(Path(temp) / "state.sqlite3")
        try:
            app = create_app(lambda: None)
            token = app.state.intake_owners.provision()
            headers = {"Authorization": f"Bearer {token}"}
            with TestClient(app) as client:
                upload = client.post(
                    "/api/gateway/intake?kind=csv&filename=di4-fixture.csv",
                    headers={**headers, "content-type": "application/octet-stream"},
                    content=payload,
                )
                if upload.status_code != 200:
                    print(json.dumps({
                        "status": "upload_failed",
                        "http_status": upload.status_code,
                        "preflight": preflight,
                    }))
                    return 1

                draft_id = upload.json().get("draft_id")
                response = client.post(
                    "/api/gateway/semantic-mapping",
                    headers=headers,
                    json={"draft_id": draft_id},
                )
                if response.status_code != 200:
                    print(json.dumps({
                        "status": "semantic_route_failed",
                        "http_status": response.status_code,
                        "preflight": preflight,
                    }))
                    return 1
                report = response.json()
        finally:
            if prior_state is None:
                os.environ.pop("NEXUSOPS_UI_STATE_FILE", None)
            else:
                os.environ["NEXUSOPS_UI_STATE_FILE"] = prior_state

    provider = report.get("ollama", {})
    policy = report.get("policy", {})
    summary = {
        "status": provider.get("status"),
        "preflight": preflight,
        "model": provider.get("model"),
        "transport": provider.get("transport"),
        "candidate_mappings": report.get("summary", {}).get("candidate_mappings"),
        "error_code": provider.get("error_code"),
        "raw_source_values_sent_to_ollama": policy.get("raw_source_values_sent_to_ollama"),
        "automatic_mapping_acceptance": policy.get("automatic_mapping_acceptance"),
        "automatic_schema_mutation": policy.get("automatic_schema_mutation"),
        "automatic_ingestion": policy.get("automatic_ingestion"),
        "elasticsearch_or_publication_attempted": False,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    approved_models = {"qwen/qwen3.8-27b", "qwen3:8b"}
    if (
        provider.get("status") == "completed"
        and provider.get("transport") == "v1_model_gateway"
        and provider.get("model") in approved_models
    ):
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
