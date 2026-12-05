"""The two custom Presidio recognizers in privacy/scan_free_text.py (no database, no spaCy model needed)."""
from scan_free_text import TITLED_NAME, NpiRecognizer


def found(recognizer, entity, text):
    return [text[r.start:r.end] for r in recognizer.analyze(text, entities=[entity]) if r.score >= 0.6]


def test_npi_needs_a_valid_check_digit():
    assert found(NpiRecognizer(), "NPI", "Meeting with Dr. X (1234567893)") == ["1234567893"]
    assert found(NpiRecognizer(), "NPI", "Invoice 1234567890 paid") == []      # wrong check digit


def test_npi_glued_to_a_word_is_still_found():
    assert found(NpiRecognizer(), "NPI", "NPI 1234567893on 9/6/25") == ["1234567893"]
    assert found(NpiRecognizer(), "NPI", "ref 91234567893") == []              # part of a longer number


def test_titled_name_is_case_sensitive_after_the_first_word():
    assert found(TITLED_NAME, "TITLED_NAME", "Lunch with Drs. Kline and Moore, staff") == ["Drs. Kline and Moore"]
    assert found(TITLED_NAME, "TITLED_NAME", "Lunch demo with Dr ferrera and team") == ["Dr ferrera"]
    assert found(TITLED_NAME, "TITLED_NAME", "Drinks with physicians") == []
