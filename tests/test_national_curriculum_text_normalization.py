from tools.datasets.text_normalization import normalize_official_text, normalize_search_key


def test_normalizes_arabic_presentation_forms_from_pdf_extraction():
    extracted = "\ufb90\ufe8e\u0631\ufeb7\ufee8\ufe8e\ufeb3\ufbfd"

    assert normalize_official_text(extracted) == "کارشناسی"


def test_normalizes_arabic_yeh_and_kaf_to_persian_forms():
    assert normalize_official_text("ي ك") == "ی ک"


def test_normalization_is_idempotent_for_normal_persian_text():
    text = "ریاضی عمومی 1 و سرفصل‌های درس"

    assert normalize_official_text(normalize_official_text(text)) == normalize_official_text(text)


def test_search_key_matches_arabic_persian_yeh_and_joiner_variants():
    assert normalize_search_key("الگوریتم\u200cهاي   پيشرفته") == "الگوریتمهای پیشرفته"
