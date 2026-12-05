-- Per company: totals WITH medians, and everyday payments apart from licence/acquisition deals (ISS-010).
-- "How much does company X pay doctors?" is answered by everyday_usd; deal money is shown separately.

select
    p.payer_id,
    d.payer_name,
    count(*)                                                            as records,
    count(distinct p.recipient_npi)                                     as distinct_npis,
    sum(p.amount_usd)                                                   as total_usd,
    sum(p.amount_usd) filter (where p.nature_group = 'everyday')        as everyday_usd,
    sum(p.amount_usd) filter (where p.nature_group <> 'everyday')       as deals_usd,
    median(p.amount_usd)                                                as median_usd,
    max(p.amount_usd)                                                   as max_usd,
    round(100 * sum(p.amount_usd) / sum(sum(p.amount_usd)) over (), 3)  as pct_of_all_usd
from {{ ref('fct_general_payments') }} p
join {{ ref('dim_payer') }} d using (payer_id)
group by all
