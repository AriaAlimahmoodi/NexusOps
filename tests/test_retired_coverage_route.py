from scripts.run_operational_chat_mcp import answer_operational


def test_retired_indicator_requests_are_rejected_before_domain_routing():
    for question in (
        "mandatory_course_coverage for bachelor",
        "پوشش مهارت طراحی دیجیتال در دروس اجباری کارشناسی چقدر است؟",
        "پوشش واحدهای الزامی این دانشجو را حساب کن",
    ):
        result = answer_operational(question)
        assert result["status"] == "unsupported"
        assert result["reason"] == "indicator_retired"
        assert result["evidence"] is None


def test_documented_curriculum_coverage_is_not_classified_as_retired():
    from scripts.run_operational_chat_mcp import _is_retired_coverage_request

    assert not _is_retired_coverage_request("پوشش مستند درس‌های برنامهٔ ملی را توضیح بده")
