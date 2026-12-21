from decimal import ROUND_HALF_UP, Decimal, InvalidOperation


def parse_hundredths(
    raw: object, *, label: str, min_value: int, max_value: int
) -> int:
    """Parse a decimal value (up to 2 decimal places) into hundredths/cents/bps."""
    value_str = str(raw if raw is not None else "").strip()
    if not value_str:
        raise ValueError(f"{label} is required")
    try:
        amount = Decimal(value_str)
    except InvalidOperation as e:
        raise ValueError(f"{label} must be a valid number") from e
    if not amount.is_finite():
        raise ValueError(f"{label} must be a finite number")
    scaled = amount * 100
    if scaled != scaled.to_integral_value():
        raise ValueError(f"{label} supports at most 2 decimal places")
    result = int(scaled.quantize(Decimal(1), rounding=ROUND_HALF_UP))
    if result < min_value or result > max_value:
        raise ValueError(
            f"{label} must be between {min_value / 100:.2f} and {max_value / 100:.2f}"
        )
    return result
