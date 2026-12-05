-- Payments belong to the program year they are reported in, and cannot be dated after publication.
select record_id, payment_date, program_year, publication_date
from {{ ref('stg_general_payments') }}
where year(payment_date) <> {{ var('program_year') }}
   or payment_date > publication_date
