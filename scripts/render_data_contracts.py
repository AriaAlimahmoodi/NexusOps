"""Render field-level storage and validation rules from the effective Registry."""
from tools.dataset_registry import canonical_mapping, get_dataset_profile

DATASETS = (
    "university_graduates", "university_courses", "course_graduate_records",
    "labor_market", "skill_mapping", "job_postings", "curriculum_catalog",
    "course_skill_evidence",
)


def render():
    for dataset in DATASETS:
        profile = get_dataset_profile(dataset)
        provenance = profile["provenance_contract"]
        print(f"\n## {dataset}\n")
        print("| فیلد | نوع ذخیره | طبقه | الزام | بازه |")
        print("|---|---|---|---|---|")
        for classification in ("real", "synthetic"):
            contract = profile["validation"]
            if classification == "synthetic":
                contract = profile.get("synthetic_validation", contract)
            required = set(contract.get("required_fields", [])) | set(provenance["required_fields"])
            ranges = contract.get("expected_numeric_ranges", {})
            for field, mapping in sorted(canonical_mapping(dataset)["properties"].items()):
                bounds = ranges.get(field, {})
                interval = f'{bounds.get("min", "…")} تا {bounds.get("max", "…")}' if bounds else "—"
                if field == "data_classification":
                    rule = "تعیین در نرمال‌سازی"
                elif field in required:
                    rule = "الزامی"
                elif field in contract.get("nullable_fields", []):
                    rule = "تهی مجاز"
                else:
                    rule = "الزام حضور تعریف نشده"
                print(f'| {field} | {mapping["type"]} | {classification} | {rule} | {interval} |')


if __name__ == "__main__":
    render()
