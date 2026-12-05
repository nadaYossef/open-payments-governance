"""NPI check digit: reference implementation of the CMS rule (the dbt macro npi_check_digit_ok does the same in SQL).

An NPI is 9 base digits + 1 check digit. The check digit is the Luhn check digit of "80840" + the 9 base
digits; the prefix always contributes 24, so only the 9 digits need to be walked.
"""


def npi_check_digit(base9: str) -> int:
    if len(base9) != 9 or not base9.isdigit():
        raise ValueError("base must be 9 digits")
    total = 24
    for pos, ch in enumerate(base9, start=1):
        d = int(ch)
        if pos % 2 == 1:                       # 1st, 3rd, ... 9th digit: doubled, digits of the product added
            d *= 2
            d = d // 10 + d % 10
        total += d
    return (10 - total % 10) % 10


def is_valid_npi(npi: str | None) -> bool:
    return bool(npi) and len(npi) == 10 and npi.isdigit() and npi_check_digit(npi[:9]) == int(npi[9])
