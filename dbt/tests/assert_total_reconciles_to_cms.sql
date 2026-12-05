-- Reconciliation with the publisher (ISS-003): CMS gives no row count for PY2025, only headline totals.
-- The loaded total must be within cms_reconcile_tolerance_pct of the CMS general-payments headline.
-- Returns one row (a failure) when it is not.
with t as (
    select sum(amount_usd) as loaded_usd from {{ ref('stg_general_payments') }}
)
select
    loaded_usd,
    {{ var('cms_general_payments_usd') }}                                        as cms_headline_usd,
    round(100 * abs(loaded_usd - {{ var('cms_general_payments_usd') }})
          / {{ var('cms_general_payments_usd') }}, 3)                            as diff_pct
from t
where abs(loaded_usd - {{ var('cms_general_payments_usd') }})
      > {{ var('cms_general_payments_usd') }} * {{ var('cms_reconcile_tolerance_pct') }} / 100
