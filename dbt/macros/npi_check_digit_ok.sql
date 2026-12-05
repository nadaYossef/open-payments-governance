{#
  NPI check digit (CMS: Luhn formula over the 9 base digits with the prefix 80840, worth a constant 24).
  Positions 1,3,5,7,9 are doubled and their digits summed; positions 2,4,6,8 are added as they are.
  check digit = (10 - (24 + sum) mod 10) mod 10.   Example: 123456789 -> 3, so 1234567893 is valid.
  The Python reference (quality/npi.py) implements the same rule; both are tested on the same examples.
#}
{% macro npi_check_digit_ok(npi) -%}
(
    regexp_full_match({{ npi }}, '[0-9]{10}')
    and (10 - (24 + list_sum(list_transform(range(1, 10), lambda i:
            case when i % 2 = 1
                 then (try_cast(substr({{ npi }}, i, 1) as integer) * 2) // 10
                      + (try_cast(substr({{ npi }}, i, 1) as integer) * 2) % 10
                 else try_cast(substr({{ npi }}, i, 1) as integer)
            end))) % 10) % 10
        = try_cast(substr({{ npi }}, 10, 1) as integer)
)
{%- endmacro %}
