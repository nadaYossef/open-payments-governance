-- Every column of the shared view must have a classification whose rule allows it to be shared.
-- A new column added to v_payments_masked without a decision in governance/policy/classification.csv fails here.
-- depends_on: {{ ref('v_payments_masked') }}
-- (dbt cannot see a dependency through information_schema; without the line above this test ran BEFORE the
--  view was built and passed on an empty column list. The second branch fails if the view has no columns.)
select c.column_name, k.classification, k.shared_view_rule
from information_schema.columns c
left join {{ ref('classification') }} k on k.column_name = c.column_name
where c.table_schema = 'shared' and c.table_name = 'v_payments_masked'
  and (k.column_name is null
       or k.classification like 'personal: direct%'
       or k.classification like 'free text%'
       or k.shared_view_rule in ('drop', 'not in shared view'))
union all
select 'v_payments_masked has no columns', null, null
where not exists (select 1 from information_schema.columns
                  where table_schema = 'shared' and table_name = 'v_payments_masked')
