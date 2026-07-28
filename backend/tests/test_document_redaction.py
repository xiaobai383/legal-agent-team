"""Unit tests for stable, reversible redaction (no database)."""

from app.documents.detection import detect_pii
from app.documents.redaction import redact_text


def test_redaction_replaces_spans_with_labeled_placeholders():
    text = "身份证 440524188001010014 手机 13800138000。"

    result = redact_text(text, detect_pii(text))

    assert "440524188001010014" not in result.redacted_text
    assert "13800138000" not in result.redacted_text
    assert "【身份证_1】" in result.redacted_text
    assert "【电话_1】" in result.redacted_text


def test_same_value_maps_to_the_same_placeholder():
    text = "手机 13800138000 与 13800138000 相同。"

    result = redact_text(text, detect_pii(text))

    assert result.redacted_text.count("【电话_1】") == 2
    assert "【电话_2】" not in result.redacted_text


def test_distinct_values_get_incrementing_placeholders():
    text = "手机 13800138000 和 13900139000。"

    result = redact_text(text, detect_pii(text))

    assert "【电话_1】" in result.redacted_text
    assert "【电话_2】" in result.redacted_text


def test_redaction_is_reversible_for_the_owner():
    text = "身份证 440524188001010014 邮箱 a@b.com。"

    result = redact_text(text, detect_pii(text))
    restored = result.redacted_text
    for placeholder in result.placeholders:
        restored = restored.replace(placeholder.token, placeholder.value)

    assert restored == text


def test_empty_detection_returns_text_unchanged():
    text = "没有任何敏感信息。"

    result = redact_text(text, detect_pii(text))

    assert result.redacted_text == text
    assert result.placeholders == []
