import io
from types import SimpleNamespace

import pytest
from pypdf import PdfWriter

from app.config import get_settings
from app.extraction import (
    ClaudeExtractor,
    DocumentRejected,
    ExtractedField,
    Extraction,
    ExtractionUnavailable,
    get_extractor,
)
from app.main import app
from tests.conftest import register


def make_pdf(pages: int = 1) -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=612, height=792)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


PDF = make_pdf()


def found(value, quote=None, page=1, legibility="clear", others=()):
    return ExtractedField(
        value=value,
        evidence_quote=quote if quote is not None else f"label: {value}",
        page=page,
        legibility=legibility,
        other_values_seen=list(others),
    )


MISSING = ExtractedField(
    value=None, evidence_quote=None, page=None, legibility=None, other_values_seen=[]
)


def extraction(document_issues=(), **overrides) -> Extraction:
    fields = {
        "patient_first_name": found("Ada"),
        "patient_last_name": found("Lovelace"),
        "patient_dob": found("12/10/1960"),
        "provider_name": found("Grace Hopper", quote="Prescriber: Grace Hopper M.D."),
        "provider_npi": found("1234567893", quote="NPI: 1234567893"),
        **overrides,
    }
    return Extraction(**fields, document_issues=list(document_issues))


class FakeExtractor:
    def __init__(self, result):
        self.result = result
        self.calls = 0

    def extract(self, pdf_bytes: bytes) -> Extraction:
        self.calls += 1
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


@pytest.fixture
def use_extractor():
    def install(result) -> FakeExtractor:
        fake = FakeExtractor(result)
        app.dependency_overrides[get_extractor] = lambda: fake
        return fake

    yield install
    app.dependency_overrides.clear()


def upload(client, auth, data=PDF, filename="fax.pdf"):
    return client.post(
        "/orders/upload", files={"file": (filename, data, "application/pdf")}, headers=auth
    )


def issues(order, field):
    return order["field_details"][field]["issues"]


class TestFieldStates:
    def test_all_fields_found_and_passing(self, client, auth, use_extractor):
        use_extractor(extraction())
        response = upload(client, auth)
        order = response.json()

        assert response.status_code == 201
        assert order["status"] == "complete"
        assert order["patient_first_name"] == "Ada"
        assert order["patient_dob"] == "1960-12-10"
        assert order["patient_dob_raw"] == "12/10/1960"
        assert order["provider_npi"] == "1234567893"
        assert order["source_filename"] == "fax.pdf"
        detail = order["field_details"]["provider_npi"]
        assert detail == {
            "issues": [],
            "evidence_quote": "NPI: 1234567893",
            "page": 1,
            "source": "extracted",
            "legibility": "clear",
            "other_values_seen": [],
        }

    def test_found_but_failing_value_is_kept_and_flagged(self, client, auth, use_extractor):
        # The values on the sample fax.
        use_extractor(
            extraction(
                patient_dob=found("12/05/1900"),
                provider_npi=found("9182734556", quote="Prescriber NPI: 9182734556"),
            )
        )
        order = upload(client, auth).json()

        assert order["status"] == "needs_review"
        assert order["provider_npi"] == "9182734556"
        assert issues(order, "provider_npi") == ["npi_prefix_invalid", "npi_checksum_failed"]
        assert order["field_details"]["provider_npi"]["evidence_quote"] == (
            "Prescriber NPI: 9182734556"
        )
        assert order["patient_dob"] == "1900-12-05"
        assert issues(order, "patient_dob") == ["dob_implausible"]

    def test_field_not_in_document_is_null_not_guessed(self, client, auth, use_extractor):
        use_extractor(extraction(provider_npi=MISSING))
        order = upload(client, auth).json()

        assert order["status"] == "needs_review"
        assert order["provider_npi"] is None
        assert issues(order, "provider_npi") == ["not_found"]
        assert order["field_details"]["provider_npi"]["evidence_quote"] is None

    def test_document_with_no_fields_is_saved_with_five_not_found(
        self, client, auth, use_extractor
    ):
        use_extractor(
            extraction(
                document_issues=["not_an_order"],
                patient_first_name=MISSING,
                patient_last_name=MISSING,
                patient_dob=MISSING,
                provider_name=MISSING,
                provider_npi=MISSING,
            )
        )
        order = upload(client, auth).json()
        assert order["status"] == "needs_review"
        assert order["document_issues"] == ["not_an_order"]
        assert all(issues(order, field) == ["not_found"] for field in order["field_details"])


class TestReadingChecks:
    def test_illegible_field_is_null_even_if_the_model_returned_a_value(
        self, client, auth, use_extractor
    ):
        use_extractor(extraction(provider_npi=found("123456789", legibility="illegible", page=2)))
        order = upload(client, auth).json()
        assert order["provider_npi"] is None
        assert issues(order, "provider_npi") == ["illegible"]
        assert order["field_details"]["provider_npi"]["page"] == 2

    def test_uncertain_reading_is_kept_and_flagged(self, client, auth, use_extractor):
        use_extractor(extraction(patient_dob=found("03/18/1946", legibility="uncertain")))
        order = upload(client, auth).json()
        assert order["patient_dob"] == "1946-03-18"
        assert issues(order, "patient_dob") == ["low_confidence_read"]
        assert order["status"] == "needs_review"

    def test_value_without_a_quote_is_flagged(self, client, auth, use_extractor):
        use_extractor(extraction(patient_last_name=found("Lovelace", quote="")))
        order = upload(client, auth).json()
        assert order["patient_last_name"] == "Lovelace"
        assert issues(order, "patient_last_name") == ["no_evidence"]

    def test_npi_that_is_not_in_its_own_quote_is_flagged(self, client, auth, use_extractor):
        use_extractor(extraction(provider_npi=found("1234567893", quote="NPI: 1234567898")))
        order = upload(client, auth).json()
        assert issues(order, "provider_npi") == ["value_not_in_quote"]

    def test_npi_printed_with_spaces_matches_its_quote(self, client, auth, use_extractor):
        use_extractor(extraction(provider_npi=found("1234567893", quote="NPI 1234 567 893")))
        order = upload(client, auth).json()
        assert issues(order, "provider_npi") == []

    def test_conflicting_values_are_flagged(self, client, auth, use_extractor):
        use_extractor(extraction(patient_dob=found("12/10/1960", others=["12/10/1961"])))
        order = upload(client, auth).json()
        assert issues(order, "patient_dob") == ["conflicting_values"]
        assert order["field_details"]["patient_dob"]["other_values_seen"] == ["12/10/1961"]

    def test_same_value_in_another_format_is_not_a_conflict(self, client, auth, use_extractor):
        use_extractor(
            extraction(
                patient_dob=found("12/10/1960", others=["1960-12-10", "December 10, 1960"]),
                patient_last_name=found("Lovelace", others=["LOVELACE"]),
            )
        )
        order = upload(client, auth).json()
        assert order["status"] == "complete"
        assert order["field_details"]["patient_dob"]["other_values_seen"] == []

    def test_document_issue_forces_review_even_when_fields_pass(
        self, client, auth, use_extractor
    ):
        use_extractor(extraction(document_issues=["multiple_patients"]))
        order = upload(client, auth).json()
        assert order["status"] == "needs_review"
        assert order["document_issues"] == ["multiple_patients"]

    def test_long_quotes_are_capped(self, client, auth, use_extractor):
        use_extractor(extraction(patient_first_name=found("Ada", quote="Ada " + "x" * 500)))
        order = upload(client, auth).json()
        assert len(order["field_details"]["patient_first_name"]["evidence_quote"]) == 150


class TestRejectedUploads:
    def saved_count(self, client, auth):
        return len(client.get("/orders", headers=auth).json())

    def test_non_pdf_is_rejected_without_calling_the_model(self, client, auth, use_extractor):
        fake = use_extractor(extraction())
        response = upload(client, auth, data=b"just some text", filename="note.txt")
        assert response.status_code == 422
        assert fake.calls == 0
        assert self.saved_count(client, auth) == 0

    def test_empty_file_is_rejected(self, client, auth, use_extractor):
        use_extractor(extraction())
        assert upload(client, auth, data=b"").status_code == 422

    def test_image_renamed_to_pdf_is_rejected(self, client, auth, use_extractor):
        fake = use_extractor(extraction())
        png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
        assert upload(client, auth, data=png, filename="scan.pdf").status_code == 422
        assert fake.calls == 0

    def test_password_protected_pdf_is_rejected(self, client, auth, use_extractor):
        fake = use_extractor(extraction())
        writer = PdfWriter()
        writer.add_blank_page(width=612, height=792)
        writer.encrypt("secret")
        buffer = io.BytesIO()
        writer.write(buffer)
        response = upload(client, auth, data=buffer.getvalue())
        assert response.status_code == 422
        assert "password" in response.json()["detail"]
        assert fake.calls == 0

    def test_oversized_file_is_rejected(self, client, auth, use_extractor, monkeypatch):
        fake = use_extractor(extraction())
        monkeypatch.setattr(get_settings(), "max_upload_mb", 0)
        assert upload(client, auth).status_code == 413
        assert fake.calls == 0

    def test_too_many_pages_is_rejected(self, client, auth, use_extractor):
        fake = use_extractor(extraction())
        response = upload(client, auth, data=make_pdf(pages=51))
        assert response.status_code == 422
        assert "51 pages" in response.json()["detail"]
        assert fake.calls == 0

    def test_document_the_model_rejects_is_422_and_nothing_is_saved(
        self, client, auth, use_extractor
    ):
        use_extractor(DocumentRejected("document_rejected", "The PDF could not be processed."))
        response = upload(client, auth)
        assert response.status_code == 422
        assert response.json()["code"] == "document_rejected"
        assert self.saved_count(client, auth) == 0

    def test_model_failure_is_502_and_nothing_is_saved(self, client, auth, use_extractor):
        use_extractor(ExtractionUnavailable("extraction_failed", "The service returned an error."))
        response = upload(client, auth)
        assert response.status_code == 502
        assert response.json()["code"] == "extraction_failed"
        assert self.saved_count(client, auth) == 0

    def test_upload_requires_a_key(self, client, use_extractor):
        use_extractor(extraction())
        response = client.post("/orders/upload", files={"file": ("fax.pdf", PDF)})
        assert response.status_code == 401


class TestAfterUpload:
    def test_uploaded_order_is_private_to_its_owner(self, client, auth, use_extractor):
        use_extractor(extraction())
        order = upload(client, auth).json()
        other = register(client)
        assert client.get(f"/orders/{order['id']}", headers=other).status_code == 404
        assert client.get("/orders", headers=other).json() == []

    def test_resending_an_unchanged_value_keeps_its_evidence(self, client, auth, use_extractor):
        use_extractor(extraction(patient_dob=found("12/10/1960", legibility="uncertain")))
        order = upload(client, auth).json()
        updated = client.patch(
            f"/orders/{order['id']}",
            json={"patient_dob": "1960-12-10", "provider_npi": "1234567893"},
            headers=auth,
        ).json()
        assert updated["field_details"] == order["field_details"]
        assert updated["status"] == "needs_review"

    def test_correcting_a_value_drops_its_evidence_and_reading_issues(
        self, client, auth, use_extractor
    ):
        use_extractor(extraction(patient_dob=found("03/13/1948", legibility="uncertain")))
        order = upload(client, auth).json()
        updated = client.patch(
            f"/orders/{order['id']}", json={"patient_dob": "03/18/1946"}, headers=auth
        ).json()
        assert updated["patient_dob"] == "1946-03-18"
        assert updated["field_details"]["patient_dob"] == {
            "issues": [],
            "evidence_quote": None,
            "page": None,
            "source": "manual",
            "legibility": None,
            "other_values_seen": [],
        }
        assert updated["status"] == "complete"
        # Fields that were not corrected still carry their document evidence.
        assert updated["field_details"]["provider_npi"]["source"] == "extracted"


class TestClaudeExtractorStopReasons:
    """A 200 from the API is not always a usable result."""

    def extractor_returning(self, **response):
        client = SimpleNamespace(
            messages=SimpleNamespace(parse=lambda **kwargs: SimpleNamespace(**response))
        )
        return ClaudeExtractor(client, "test-model")

    def test_parsed_result_is_returned(self):
        expected = extraction()
        extractor = self.extractor_returning(stop_reason="end_turn", parsed_output=expected)
        assert extractor.extract(PDF) is expected

    @pytest.mark.parametrize(
        ("stop_reason", "code"),
        [
            ("refusal", "extraction_refused"),
            ("max_tokens", "extraction_truncated"),
            ("end_turn", "extraction_invalid_output"),
        ],
    )
    def test_unusable_responses_raise(self, stop_reason, code):
        extractor = self.extractor_returning(stop_reason=stop_reason, parsed_output=None)
        with pytest.raises(ExtractionUnavailable) as raised:
            extractor.extract(PDF)
        assert raised.value.code == code
