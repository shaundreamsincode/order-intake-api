from datetime import date

import pytest

from app.validation import check_name, check_npi, normalize_npi, parse_dob

TODAY = date(2026, 12, 1)
VALID_NPI = "1234567893"  # the example NPI from the CMS check-digit documentation


class TestNpi:
    def test_valid_npi_has_no_issues(self):
        assert check_npi(VALID_NPI) == []

    def test_one_wrong_digit_fails_the_checksum(self):
        assert check_npi("1234567890") == ["npi_checksum_failed"]

    def test_sample_document_npi_is_flagged(self):
        # 9182734556 from the sample fax: wrong leading digit and a failing checksum.
        assert check_npi("9182734556") == ["npi_format_invalid", "npi_checksum_failed"]

    @pytest.mark.parametrize("value", ["123456789", "12345678901", "12345A7893", ""])
    def test_wrong_length_or_non_digits_is_a_format_issue(self, value):
        assert check_npi(value) == ["npi_format_invalid"]

    def test_ten_digits_not_starting_with_1_or_2_is_a_format_issue(self):
        # A phone number is ten digits too; NPIs only ever start with 1 or 2.
        assert "npi_format_invalid" in check_npi("9125550143")

    def test_normalize_strips_spaces_and_hyphens_only(self):
        assert normalize_npi(" 1234-567 893 ") == "1234567893"
        assert normalize_npi("12345O7893") == "12345O7893"


class TestDob:
    @pytest.mark.parametrize(
        "raw",
        ["12/05/1960", "12-05-1960", "12.05.1960", "1960-12-05", "December 5, 1960", "Dec 5 1960"],
    )
    def test_common_formats_parse(self, raw):
        assert parse_dob(raw, TODAY) == (date(1960, 12, 5), [])

    def test_single_digit_month_and_day(self):
        assert parse_dob("3/7/1985", TODAY) == (date(1985, 3, 7), [])

    def test_impossible_calendar_date_is_invalid_not_corrected(self):
        assert parse_dob("2/30/1950", TODAY) == (None, ["dob_invalid"])

    @pytest.mark.parametrize("raw", ["unknown", "13/45/1960", "1960", ""])
    def test_unparseable_text_is_invalid(self, raw):
        assert parse_dob(raw, TODAY) == (None, ["dob_invalid"])

    def test_two_digit_year_is_ambiguous_not_guessed(self):
        assert parse_dob("12/05/60", TODAY) == (None, ["dob_ambiguous"])

    def test_future_date_is_implausible_but_kept(self):
        assert parse_dob("01/01/2030", TODAY) == (date(2030, 1, 1), ["dob_implausible"])

    def test_sample_document_dob_is_implausible_but_kept(self):
        # 12/05/1900 from the sample fax: a real date, more than 120 years ago.
        assert parse_dob("12/05/1900", TODAY) == (date(1900, 12, 5), ["dob_implausible"])

    def test_exactly_120_years_ago_is_still_plausible(self):
        assert parse_dob("12/01/1906", TODAY) == (date(1906, 12, 1), [])
        assert parse_dob("11/30/1906", TODAY) == (date(1906, 11, 30), ["dob_implausible"])

    def test_today_is_plausible(self):
        assert parse_dob("12/01/2026", TODAY) == (date(2026, 12, 1), [])


class TestName:
    @pytest.mark.parametrize("value", ["Marie", "O'Brien", "Núñez", "Jean-Luc", "St. James", "Li"])
    def test_real_names_pass(self, value):
        assert check_name(value) == []

    @pytest.mark.parametrize("value", ["", "   ", "Marie2", "210943812"])
    def test_empty_or_digit_bearing_names_are_invalid(self, value):
        assert check_name(value) == ["name_invalid"]
