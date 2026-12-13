"""Run shared V1 semantic suggestions against a source profile."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from tools.dataset_registry import DATASET_PROFILES
from tools.ollama_semantic_assist import OllamaSemanticAssistant
from tools.semantic_matching import match_source_profile


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Generate review-only semantic suggestions with the configured V1 gateway."
    )
    parser.add_argument("profile", help="Path to a source profile JSON file.")
    parser.add_argument(
        "--output",
        default="ollama-semantic-assist-report.json",
        help="Output report path.",
    )
    parser.add_argument(
        "--url",
        default=None,
        help="Retired override; use V1 provider settings.",
    )
    parser.add_argument(
        "--model",
        default=None,
        help="Retired override; use V1 model settings.",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=None,
        help="Retired override; use V1 timeout settings.",
    )
    args = parser.parse_args()

    profile_path = Path(args.profile)
    with profile_path.open("r", encoding="utf-8") as stream:
        source_profile = json.load(stream)

    if any(value is not None for value in (args.url, args.model, args.timeout)):
        parser.error("Configure provider, model and timeout through V1 settings.")
    assistant = OllamaSemanticAssistant()
    deterministic_report = match_source_profile(
        source_profile,
        DATASET_PROFILES.values(),
    )
    report = assistant.analyze(
        source_profile,
        list(DATASET_PROFILES.values()),
        existing_matches=deterministic_report["matches"],
        existing_bilingual_pairs=deterministic_report["bilingual_field_pairs"],
    )
    output_path = Path(args.output)
    output_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    print(json.dumps({
        "status": report["status"],
        "model": report["model"],
        "suggestions": len(report["suggestions"]),
        "bilingual_pair_suggestions": len(report["bilingual_pair_suggestions"]),
        "rejected_model_items": report["rejected_model_items"],
        "duplicate_model_items": report.get("duplicate_model_items", 0),
        "report_path": str(output_path),
        "error_code": report.get("error_code"),
    }, ensure_ascii=False, indent=2))
    return 0 if report["status"] == "completed" else 2


if __name__ == "__main__":
    raise SystemExit(main())
