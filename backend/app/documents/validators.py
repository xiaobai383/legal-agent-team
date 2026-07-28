"""Checksum validators for fixed-format Chinese personal identifiers.

These turn "looks like an ID" into "is a structurally valid ID", which keeps
detection precise and avoids redacting arbitrary digit runs. Each validator is
pure and side-effect free.
"""

from __future__ import annotations

# GB 11643-1999 resident identity card (18 characters).
_ID_WEIGHTS = (7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2)
_ID_CHECKS = ("1", "0", "X", "9", "8", "7", "6", "5", "4", "3", "2")

# GB 32100-2015 unified social credit code (18 characters).
_USCC_CHARSET = "0123456789ABCDEFGHJKLMNPQRTUWXY"
_USCC_WEIGHTS = (1, 3, 9, 27, 19, 26, 16, 17, 20, 29, 25, 13, 8, 24, 10, 30, 28)
_USCC_INDEX = {char: index for index, char in enumerate(_USCC_CHARSET)}


def is_valid_resident_id(value: str) -> bool:
    if len(value) != 18:
        return False
    body, check = value[:17], value[17].upper()
    if not body.isdigit():
        return False
    total = sum(int(digit) * weight for digit, weight in zip(body, _ID_WEIGHTS))
    return _ID_CHECKS[total % 11] == check


def is_valid_bank_card(value: str) -> bool:
    if not value.isdigit() or not (13 <= len(value) <= 19):
        return False
    total = 0
    for position, digit in enumerate(reversed(value)):
        number = int(digit)
        if position % 2 == 1:
            number *= 2
            if number > 9:
                number -= 9
        total += number
    return total % 10 == 0


def is_valid_uscc(value: str) -> bool:
    if len(value) != 18:
        return False
    body, check = value[:17], value[17]
    if any(char not in _USCC_INDEX for char in value):
        return False
    total = sum(
        _USCC_INDEX[char] * weight for char, weight in zip(body, _USCC_WEIGHTS)
    )
    remainder = 31 - (total % 31)
    expected_index = 0 if remainder == 31 else remainder
    return _USCC_CHARSET[expected_index] == check
