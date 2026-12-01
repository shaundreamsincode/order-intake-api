"""How field values, their issues and the order status fit together.

Each of the five fields is in one of three states:

- present and passing: the value is stored and has no issues
- present and failing a check: the value is still stored, with issue codes
- absent: the value is null, with `not_found` (extraction) or `not_provided` (manual)

Both the manual endpoints and PDF extraction go through this module, so the
rules are the same whichever way a value arrives.
"""

import re
from datetime import date
from typing import Any

from app.extraction import ExtractedField, Extraction
from app.models import Order, utcnow
from app.validation import check_name, check_npi, normalize_npi, parse_dob

FIELDS = ("patient_first_name", "patient_last_name", "patient_dob", "provider_name", "provider_npi")
# Names are cleaned up on the way out of the document (credentials dropped,
# "Last, First" reordered), so only these two are compared with their quote.
QUOTE_CHECKED_FIELDS = ("patient_dob", "provider_npi")
MAX_QUOTE_CHARS = 150

STATUS_COMPLETE = "complete"
STATUS_NEEDS_REVIEW = "needs_review"
STATUS_REVIEWED = "reviewed"


def clean(value: str | None) -> str | None:
    """Trim a value; a blank one counts as absent."""
    if value is None:
        return None
    value = value.strip()
    return value or None


def new_detail(source: str, issues: list[str] | None = None, **extra: Any) -> dict[str, Any]:
    return {
        "issues": issues or [],
        "evidence_quote": None,
        "page": None,
        "source": source,
        "legibility": None,
        "other_values_seen": [],
        **extra,
    }


def store_value(order: Order, field: str, value: str | None, today: date | None = None) -> list[str]:
    """Write a cleaned value to the order's columns and return its value issues.

    A value that fails a check is stored anyway. For the date of birth the text
    as given always goes to `patient_dob_raw`; `patient_dob` is set only when
    that text is a real calendar date.
    """
    if field == "patient_dob":
        if value is None:
            order.patient_dob = None
            order.patient_dob_raw = None
            return []
        dob, issues = parse_dob(value, today)
        order.patient_dob = dob
        order.patient_dob_raw = value
        return issues
    if value is None:
        setattr(order, field, None)
        return []
    if field == "provider_npi":
        value = normalize_npi(value)
        order.provider_npi = value
        return check_npi(value)
    setattr(order, field, value)
    return check_name(value)


def is_same_value(order: Order, field: str, value: str | None) -> bool:
    """Whether a submitted value is the one already stored."""
    if field == "patient_dob":
        if value is None:
            return order.patient_dob_raw is None
        if value == order.patient_dob_raw:
            return True
        dob, _ = parse_dob(value)
        return dob is not None and dob == order.patient_dob
    if value is not None and field == "provider_npi":
        value = normalize_npi(value)
    return getattr(order, field) == value


def set_manual_value(order: Order, field: str, value: str | None) -> None:
    """Record a value typed by a person. It replaces any evidence from a document."""
    value = clean(value)
    issues = store_value(order, field, value)
    if value is None:
        issues = ["not_provided"]
    # Reassign the dict: the JSON column does not notice in-place changes.
    order.field_details = {**order.field_details, field: new_detail("manual", issues)}


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text).casefold()


def _value_in_quote(field: str, value: str, quote: str) -> bool:
    if field == "provider_npi":
        return normalize_npi(value) in normalize_npi(quote)
    return _squash(value) in _squash(quote)


def _differs(field: str, value: str, other: str) -> bool:
    """Whether another value seen in the document really is a different value."""
    if field == "patient_dob":
        date_a, _ = parse_dob(value)
        date_b, _ = parse_dob(other)
        if date_a is not None and date_b is not None:
            return date_a != date_b
    if field == "provider_npi":
        return normalize_npi(value) != normalize_npi(other)
    return _squash(value) != _squash(other)


def set_extracted_value(order: Order, field: str, extracted: ExtractedField) -> None:
    """Record what the model read for one field, with the checks on that reading."""
    value = clean(extracted.value)
    quote = clean(extracted.evidence_quote)
    legibility = extracted.legibility

    if legibility == "illegible":
        # The field is on the page but could not be read. Whatever the model
        # returned for it would be a guess, so it is not stored.
        store_value(order, field, None)
        issues = ["illegible"]
    elif value is None:
        store_value(order, field, None)
        issues = ["not_found"]
        legibility = None
    else:
        issues = store_value(order, field, value)
        if quote is None:
            issues.append("no_evidence")
        elif field in QUOTE_CHECKED_FIELDS and not _value_in_quote(field, value, quote):
            issues.append("value_not_in_quote")
        if legibility == "uncertain":
            issues.append("low_confidence_read")

    others: list[str] = []
    if value is not None:
        for other in extracted.other_values_seen:
            other = clean(other)
            if other and other not in others and _differs(field, value, other):
                others.append(other)
        if others:
            issues.append("conflicting_values")

    order.field_details = {
        **order.field_details,
        field: new_detail(
            "extracted",
            issues,
            evidence_quote=quote[:MAX_QUOTE_CHARS] if quote else None,
            page=extracted.page,
            legibility=legibility,
            other_values_seen=others,
        ),
    }


def apply_extraction(order: Order, extraction: Extraction) -> None:
    for field in FIELDS:
        set_extracted_value(order, field, getattr(extraction, field))
    order.document_issues = list(dict.fromkeys(extraction.document_issues))
    order.status = compute_status(order)


def compute_status(order: Order) -> str:
    has_issues = any(order.field_details.get(field, {}).get("issues") for field in FIELDS)
    if has_issues or order.document_issues:
        return STATUS_NEEDS_REVIEW
    return STATUS_COMPLETE


def apply_manual_update(order: Order, values: dict[str, str | None]) -> bool:
    """Apply corrections from a person. Returns whether any value changed.

    A field sent back unchanged is left alone, so it keeps its evidence quote
    and any issue that came from reading the document.
    """
    changed = False
    for field, value in values.items():
        if is_same_value(order, field, clean(value)):
            continue
        set_manual_value(order, field, value)
        changed = True
    if changed:
        order.status = compute_status(order)
    order.updated_at = utcnow()
    return changed
