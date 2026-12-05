"""NPI check digit: the same examples as the dbt unit test npi_check_digit_and_registry_checks."""
import pytest

from npi import is_valid_npi, npi_check_digit


def test_cms_example_is_valid():
    assert npi_check_digit("123456789") == 3
    assert is_valid_npi("1234567893")


@pytest.mark.parametrize("npi", ["1234567890", "1234567894", "1245319598"])
def test_one_wrong_digit_is_caught(npi):
    assert not is_valid_npi(npi)


def test_second_example_matches_the_dbt_unit_test():
    assert is_valid_npi("1245319599")


@pytest.mark.parametrize("npi", [None, "", "123456789", "12345678930", "12345678a3"])
def test_wrong_shape_is_invalid_not_an_error(npi):
    assert not is_valid_npi(npi)
