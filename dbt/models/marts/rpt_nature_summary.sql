-- Per nature of payment: how many, how much, and how typical (median, 90th percentile) vs extreme (max).

select
    payment_nature,
    nature_group,
    count(*)                                         as records,
    sum(amount_usd)                                  as total_usd,
    round(100 * sum(amount_usd) / sum(sum(amount_usd)) over (), 2) as pct_of_all_usd,
    median(amount_usd)                               as median_usd,
    quantile_cont(amount_usd, 0.9)                   as p90_usd,
    max(amount_usd)                                  as max_usd
from {{ ref('fct_general_payments') }}
group by all
