"""Money helpers. All arithmetic is done on integer minor units (paise, cents)."""
import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Mapping

# ISO 4217 minor units for currencies that differ from the default of 2.
_MINOR_UNITS = {
    "BHD": 3, "IQD": 3, "JOD": 3, "KWD": 3, "LYD": 3, "OMR": 3, "TND": 3,
    "CLP": 0, "ISK": 0, "JPY": 0, "KRW": 0, "PYG": 0, "UGX": 0, "VND": 0,
}
_CURRENCY_RE = re.compile(r"^[A-Z]{3}$")


class MoneyError(ValueError):
    pass


def normalize_currency(code: str) -> str:
    code = (code or "").strip().upper()
    if not _CURRENCY_RE.match(code):
        raise MoneyError(f"Invalid currency code: {code!r} (expected 3 letters, e.g. INR)")
    return code


def minor_units(currency: str) -> int:
    return _MINOR_UNITS.get(currency, 2)


def parse_decimal(value) -> Decimal:
    try:
        d = Decimal(str(value).strip())
    except (InvalidOperation, AttributeError):
        raise MoneyError(f"Not a valid number: {value!r}")
    if not d.is_finite():
        raise MoneyError(f"Not a valid number: {value!r}")
    return d


def to_minor(amount, currency: str) -> int:
    """'120.50' USD -> 12050. Rejects more decimals than the currency allows."""
    d = parse_decimal(amount)
    scaled = d.scaleb(minor_units(currency))
    if scaled != scaled.to_integral_value():
        raise MoneyError(
            f"{currency} supports at most {minor_units(currency)} decimal places, got {amount}"
        )
    return int(scaled)


def to_major_str(minor: int, currency: str) -> str:
    mu = minor_units(currency)
    return f"{Decimal(minor).scaleb(-mu):.{mu}f}"


def convert_to_base(
    amount_minor: int, currency: str, base_currency: str, rates: Mapping[str, Decimal]
) -> int:
    """Convert minor units of `currency` into minor units of `base_currency`.

    `rates[c]` is the value of 1 unit of `c` in a common reference currency,
    so any pair converts via the cross rate rates[currency] / rates[base].
    """
    if currency == base_currency:
        return amount_minor
    for code in (currency, base_currency):
        if code not in rates:
            raise MoneyError(f"No exchange rate set for {code}")
    major = Decimal(amount_minor).scaleb(-minor_units(currency))
    base_major = major * rates[currency] / rates[base_currency]
    return int(base_major.scaleb(minor_units(base_currency)).quantize(Decimal(1), ROUND_HALF_UP))
