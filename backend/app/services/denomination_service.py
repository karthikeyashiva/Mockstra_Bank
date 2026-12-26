"""Backend integer-paise cash denomination validator and totalizer."""

from __future__ import annotations

from typing import Mapping

from app.utils.errors import ApiError
from app.utils.indian_words import paise_to_indian_words

VALID_DENOMINATIONS_RUPEES = (2000, 500, 200, 100, 50, 20, 10, 5, 1)


def parse_and_calculate_denominations(
    raw_denominations: Mapping[str | int, int | str],
    *,
    allow_one_rupee: bool = True,
) -> tuple[list[tuple[int, int, int]], int, str]:
    """Validate note counts (non-negative integers only) and compute total in paise.

    Returns ``([(denomination_paise, note_count, line_total_paise), ...], total_paise, amount_words)``.
    """
    if not isinstance(raw_denominations, Mapping):
        raise ApiError("INVALID_DENOMINATIONS", "Denomination counts map is required.", 400)

    normalized: dict[int, int] = {}
    for raw_key, raw_count in raw_denominations.items():
        if isinstance(raw_key, bool):
            raise ApiError("INVALID_DENOMINATION", "Invalid denomination note key.", 400)
        try:
            rupee_val = int(raw_key)
        except (TypeError, ValueError):
            raise ApiError("INVALID_DENOMINATION", f"Unsupported cash note value: {raw_key}.", 400)

        if rupee_val not in VALID_DENOMINATIONS_RUPEES or (rupee_val == 1 and not allow_one_rupee):
            raise ApiError("INVALID_DENOMINATION", f"Unsupported cash note value: ₹{rupee_val}.", 400)

        if isinstance(raw_count, bool) or isinstance(raw_count, float):
            raise ApiError(
                "INVALID_NOTE_COUNT",
                f"Cash note count for ₹{rupee_val} must be a non-negative whole number.",
                400,
            )
        try:
            count = int(raw_count)
        except (TypeError, ValueError):
            raise ApiError(
                "INVALID_NOTE_COUNT",
                f"Cash note count for ₹{rupee_val} must be a non-negative whole number.",
                400,
            )
        if str(raw_count).strip() != str(count) and not isinstance(raw_count, int):
            raise ApiError(
                "INVALID_NOTE_COUNT",
                f"Cash note count for ₹{rupee_val} cannot contain decimals.",
                400,
            )
        if count < 0 or count > 100_000:
            raise ApiError(
                "INVALID_NOTE_COUNT",
                f"Cash note count for ₹{rupee_val} must be between 0 and 100,000.",
                400,
            )
        normalized[rupee_val] = normalized.get(rupee_val, 0) + count

    lines: list[tuple[int, int, int]] = []
    total_paise = 0
    for rupee_val in VALID_DENOMINATIONS_RUPEES:
        count = normalized.get(rupee_val, 0)
        if count == 0:
            continue
        denom_paise = rupee_val * 100
        line_total = denom_paise * count
        lines.append((denom_paise, count, line_total))
        total_paise += line_total

    if total_paise <= 0:
        raise ApiError(
            "ZERO_AMOUNT",
            "Total transaction amount must be greater than ₹0.00.",
            400,
        )

    return lines, total_paise, paise_to_indian_words(total_paise)
