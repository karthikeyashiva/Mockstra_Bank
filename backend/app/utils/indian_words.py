"""Integer-paise Indian numbering system words converter (no floating point)."""

from __future__ import annotations

_ONES = [
    "",
    "One",
    "Two",
    "Three",
    "Four",
    "Five",
    "Six",
    "Seven",
    "Eight",
    "Nine",
    "Ten",
    "Eleven",
    "Twelve",
    "Thirteen",
    "Fourteen",
    "Fifteen",
    "Sixteen",
    "Seventeen",
    "Eighteen",
    "Nineteen",
]

_TENS = [
    "",
    "",
    "Twenty",
    "Thirty",
    "Forty",
    "Fifty",
    "Sixty",
    "Seventy",
    "Eighty",
    "Ninety",
]


def _two_digit(n: int) -> str:
    if n < 20:
        return _ONES[n]
    tens_part = _TENS[n // 10]
    ones_part = _ONES[n % 10]
    return f"{tens_part} {ones_part}".strip()


def _three_digit(n: int) -> str:
    hundreds = n // 100
    rem = n % 100
    parts: list[str] = []
    if hundreds:
        parts.append(f"{_ONES[hundreds]} Hundred")
    if rem:
        parts.append(_two_digit(rem))
    return " ".join(parts)


def _int_to_indian_words(num: int) -> str:
    if num == 0:
        return "Zero"
    parts: list[str] = []
    crores = num // 10_000_000
    rem = num % 10_000_000
    if crores:
        crore_words = _int_to_indian_words(crores) if crores >= 100 else _two_digit(crores)
        parts.append(f"{crore_words} Crore")

    lakhs = rem // 100_000
    rem %= 100_000
    if lakhs:
        parts.append(f"{_two_digit(lakhs)} Lakh")

    thousands = rem // 1_000
    rem %= 1_000
    if thousands:
        parts.append(f"{_two_digit(thousands)} Thousand")

    if rem:
        parts.append(_three_digit(rem))

    return " ".join(parts)


def paise_to_indian_words(paise: int) -> str:
    """Convert non-negative integer paise to Indian English currency words."""
    if not isinstance(paise, int) or paise < 0:
        raise ValueError("paise must be a non-negative integer.")
    rupees = paise // 100
    rem_paise = paise % 100
    if rupees == 0 and rem_paise == 0:
        return "Zero Rupees Only"

    r_unit = "Rupee" if rupees == 1 else "Rupees"
    p_unit = "Paisa" if rem_paise == 1 else "Paise"
    if rupees > 0 and rem_paise == 0:
        return f"{_int_to_indian_words(rupees)} {r_unit} Only"
    if rupees == 0 and rem_paise > 0:
        return f"{_int_to_indian_words(rem_paise)} {p_unit} Only"
    return f"{_int_to_indian_words(rupees)} {r_unit} and {_int_to_indian_words(rem_paise)} {p_unit} Only"


def format_inr_paise(paise: int) -> str:
    """Format integer paise using Indian digit grouping (e.g., ₹1,25,000.50)."""
    sign = "-" if paise < 0 else ""
    abs_p = abs(paise)
    rupees = abs_p // 100
    rem = abs_p % 100
    s = str(rupees)
    if len(s) > 3:
        last3 = s[-3:]
        rest = s[:-3]
        groups: list[str] = []
        while len(rest) > 2:
            groups.append(rest[-2:])
            rest = rest[:-2]
        if rest:
            groups.append(rest)
        grouped = ",".join(reversed(groups)) + "," + last3
    else:
        grouped = s
    return f"{sign}₹{grouped}.{rem:02d}"
