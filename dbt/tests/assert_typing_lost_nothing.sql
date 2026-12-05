-- Typing in staging uses try_cast: a value that does not fit becomes NULL instead of failing the build.
-- That is only safe if something counts those NULLs. For every typed column: delivered (non-blank) in
-- raw = present (non-null) in staging. Any row returned names a column that lost values.

with raw_counts as (
    select
        count(*) filter (where trim(Record_ID) <> '')                                   as record_id,
        count(*) filter (where trim(Total_Amount_of_Payment_USDollars) <> '')           as amount_usd,
        count(*) filter (where trim(Date_of_Payment) <> '')                             as payment_date,
        count(*) filter (where trim(Number_of_Payments_Included_in_Total_Amount) <> '') as payments_in_record,
        count(*) filter (where trim(Applicable_Manufacturer_or_Applicable_GPO_Making_Payment_ID) <> '') as payer_id,
        count(*) filter (where trim(Covered_Recipient_Profile_ID) <> '')                as recipient_profile_id,
        count(*) filter (where trim(Program_Year) <> '')                                as program_year,
        count(*) filter (where trim(Payment_Publication_Date) <> '')                    as publication_date,
        count(*) filter (where trim(Covered_Recipient_Type) <> '')                      as recipient_type
    from {{ source('raw', 'op_general_payments') }}
),

typed_counts as (
    select
        count(record_id) as record_id, count(amount_usd) as amount_usd, count(payment_date) as payment_date,
        count(payments_in_record) as payments_in_record, count(payer_id) as payer_id,
        count(recipient_profile_id) as recipient_profile_id, count(program_year) as program_year,
        count(publication_date) as publication_date, count(recipient_type) as recipient_type
    from {{ ref('stg_general_payments') }}
)

select r.column_name, r.delivered, t.typed, r.delivered - t.typed as lost
from (unpivot raw_counts on columns(*) into name column_name value delivered) r
join (unpivot typed_counts on columns(*) into name column_name value typed) t using (column_name)
where r.delivered <> t.typed
