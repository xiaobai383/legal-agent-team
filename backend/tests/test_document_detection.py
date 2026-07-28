"""Unit tests for rules + checksum PII detection (no database)."""

from app.documents.detection import DetectedSpan, detect_pii


def _by_category(spans: list[DetectedSpan]) -> dict[str, list[str]]:
    grouped: dict[str, list[str]] = {}
    for span in spans:
        grouped.setdefault(span.category, []).append(span.value)
    return grouped


def test_detects_resident_id_with_valid_checksum():
    text = "当事人身份证号码为 440524188001010014 请核对。"

    spans = detect_pii(text)

    grouped = _by_category(spans)
    assert grouped["resident_id"] == ["440524188001010014"]
    # Offsets point back to the exact substring.
    span = next(s for s in spans if s.category == "resident_id")
    assert text[span.start : span.end] == "440524188001010014"


def test_rejects_resident_id_with_invalid_checksum():
    text = "无效证件 440524188001010015 不应命中。"

    spans = detect_pii(text)

    assert all(span.category != "resident_id" for span in spans)


def test_detects_bank_card_uscc_phone_and_email():
    text = (
        "卡号 6011000990139424，"
        "统一社会信用代码 91350100M000100Y43，"
        "手机 13800138000，"
        "邮箱 zhang.san@example.com。"
    )

    grouped = _by_category(detect_pii(text))

    assert grouped["bank_card"] == ["6011000990139424"]
    assert grouped["uscc"] == ["91350100M000100Y43"]
    assert grouped["phone"] == ["13800138000"]
    assert grouped["email"] == ["zhang.san@example.com"]


def test_amounts_and_dates_are_not_flagged():
    text = "合同金额为 1250000.00 元，签署日期 2026-07-28，履行期 90 天。"

    spans = detect_pii(text)

    assert spans == []


def test_resident_id_is_not_double_counted_as_bank_card():
    text = "证件 440524188001010014 结束。"

    grouped = _by_category(detect_pii(text))

    assert grouped.get("resident_id") == ["440524188001010014"]
    assert "bank_card" not in grouped


def test_repeated_value_yields_multiple_spans():
    text = "13800138000 与 13800138000 是同一号码。"

    phones = [s for s in detect_pii(text) if s.category == "phone"]

    assert len(phones) == 2
    assert phones[0].start < phones[1].start
