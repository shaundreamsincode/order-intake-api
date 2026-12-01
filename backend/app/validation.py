"""Checks on individual field values.

Every function here is pure and returns issue codes. Nothing in this module
changes or drops a value: a value that fails a check is kept and flagged, so a
person can correct it.
"""

import re
from datetime import date, datetime

MAX_AGE_YEARS = 120

_NUMERIC_DATE = re.compile(r"^(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{2}|\d{4})$")
_ISO_DATE = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})$")
_MONTH_NAME_FORMATS = (
    "%B %d, %Y",
    "%b %d, %Y",
    "%B %d %Y",
    "%b %d %Y",
    "%d %B %Y",
    "%d %b %Y",
)


def normalize_npi(value: str) -> str:
    """Remove the spaces and hyphens a form may print inside an NPI. Nothing else."""
    return re.sub(r"[\s\-]", "", value)


def _luhn_ok(digits: str) -> bool:
    total = 0
    for position, char in enumerate(reversed(digits)):
        digit = int(char)
        if position % 2 == 1:
            digit *= 2
            if digit > 9:
                digit -= 9
        total += digit
    return total % 10 == 0


def check_npi(value: str) -> list[str]:
    """Check an already-normalised NPI."""
    if not re.fullmatch(r"\d{10}", value):
        return ["npi_format_invalid"]
    issues = []
    if value[0] not in "12":
        # NPIs are only issued starting with 1 or 2. This also catches a phone
        # number that was read as the NPI.
        issues.append("npi_prefix_invalid")
    # The NPI check digit is Luhn over the number prefixed with 80840.
    if not _luhn_ok("80840" + value):
        issues.append("npi_checksum_failed")
    return issues


def _years_before(day: date, years: int) -> date:
    try:
        return day.replace(year=day.year - years)
    except ValueError:  # 29 February in a non-leap target year
        return day.replace(year=day.year - years, day=28)


def _plausibility(dob: date, today: date) -> list[str]:
    if dob > today or dob < _years_before(today, MAX_AGE_YEARS):
        return ["dob_implausible"]
    return []


def parse_dob(raw: str, today: date | None = None) -> tuple[date | None, list[str]]:
    """Parse a date of birth as written on a US document (month first).

    Returns the date when the text is a real calendar date, plus issue codes.
    An impossible date is never adjusted to a nearby real one, and a two-digit
    year is never expanded to a century.
    """
    today = today or date.today()
    text = raw.strip()

    parts: tuple[str, str, str] | None = None  # year, month, day
    if match := _NUMERIC_DATE.match(text):
        month, day, year = match.groups()
        if len(year) == 2:
            return None, ["dob_ambiguous"]
        parts = (year, month, day)
    elif match := _ISO_DATE.match(text):
        parts = (match[1], match[2], match[3])

    if parts is not None:
        try:
            dob = date(*(int(part) for part in parts))
        except ValueError:
            return None, ["dob_invalid"]
        return dob, _plausibility(dob, today)

    for fmt in _MONTH_NAME_FORMATS:
        try:
            dob = datetime.strptime(text, fmt).date()
        except ValueError:
            continue
        return dob, _plausibility(dob, today)

    return None, ["dob_invalid"]


def check_name(value: str) -> list[str]:
    """Flag only what is certainly not a name: nothing at all, or digits.

    Anything stricter would flag real names such as O'Brien, Núñez or Li.
    """
    if not value.strip() or any(char.isdigit() for char in value):
        return ["name_invalid"]
    return []
