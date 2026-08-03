"""Unit tests for Chinese-PII checksum validators (no database)."""

import pytest

from app.documents.validators import (
    is_valid_bank_card,
    is_valid_resident_id,
    is_valid_uscc,
)


@pytest.mark.parametrize("value", ["440524188001010014", "11010519491231002X"])
def test_valid_resident_ids_pass_gb11643_checksum(value):
    assert is_valid_resident_id(value)


@pytest.mark.parametrize(
    "value",
    [
        "440524188001010015",  # wrong check digit
        "44052418800101001",  # too short
        "abc524188001010014",  # non-numeric body
        "",
    ],
)
def test_invalid_resident_ids_are_rejected(value):
    assert not is_valid_resident_id(value)


@pytest.mark.parametrize("value", ["4111111111111111", "6011000990139424"])
def test_valid_bank_cards_pass_luhn(value):
    assert is_valid_bank_card(value)


@pytest.mark.parametrize(
    "value",
    [
        "4111111111111112",  # fails Luhn
        "123",  # too short
        "abcd111111111111",  # non-numeric
    ],
)
def test_invalid_bank_cards_are_rejected(value):
    assert not is_valid_bank_card(value)


@pytest.mark.parametrize("value", ["91350100M000100Y43"])
def test_valid_uscc_passes_gb32100_checksum(value):
    assert is_valid_uscc(value)


@pytest.mark.parametrize(
    "value",
    [
        "91350100M000100Y44",  # wrong check char
        "91350100M000100Y4",  # too short
        "91350100I000100Y43",  # contains excluded letter I
    ],
)
def test_invalid_uscc_are_rejected(value):
    assert not is_valid_uscc(value)
