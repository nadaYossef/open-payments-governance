-- One row per payment record, typed and renamed. No business rules beyond typing and labelling:
-- every value that does not type is kept as NULL here and caught by assert_typing_lost_nothing.
-- Person-level columns (names, street address) stay in staging only; marts carry ids, not people.

with src as (
    select * from {{ source('raw', 'op_general_payments') }}
)

select
    try_cast(Record_ID as bigint)                                            as record_id,
    Change_Type                                                              as change_type,
    case Covered_Recipient_Type
        when 'Covered Recipient Physician'                  then 'physician'
        when 'Covered Recipient Non-Physician Practitioner' then 'non_physician_practitioner'
        when 'Covered Recipient Teaching Hospital'          then 'teaching_hospital'
    end                                                                      as recipient_type,

    -- recipient: identifiers
    nullif(trim(Covered_Recipient_NPI), '')                                  as recipient_npi,
    try_cast(nullif(Covered_Recipient_Profile_ID, '') as bigint)             as recipient_profile_id,
    nullif(Teaching_Hospital_CCN, '')                                        as teaching_hospital_ccn,
    nullif(Teaching_Hospital_Name, '')                                       as teaching_hospital_name,

    -- recipient: person and address (classified personal; see governance/classification.csv)
    nullif(Covered_Recipient_First_Name, '')                                 as recipient_first_name,
    nullif(Covered_Recipient_Middle_Name, '')                                as recipient_middle_name,
    nullif(Covered_Recipient_Last_Name, '')                                  as recipient_last_name,
    nullif(Covered_Recipient_Name_Suffix, '')                                as recipient_name_suffix,
    nullif(Recipient_Primary_Business_Street_Address_Line1, '')              as recipient_address_line1,
    nullif(Recipient_Primary_Business_Street_Address_Line2, '')              as recipient_address_line2,
    nullif(Recipient_City, '')                                               as recipient_city,
    nullif(Recipient_State, '')                                              as recipient_state,
    left(nullif(Recipient_Zip_Code, ''), 5)                                  as recipient_zip5,
    nullif(Recipient_Country, '')                                            as recipient_country,

    -- recipient: practice
    nullif(Covered_Recipient_Primary_Type_1, '')                             as recipient_primary_type,
    nullif(Covered_Recipient_Specialty_1, '')                                as recipient_specialty,

    -- payer
    try_cast(Applicable_Manufacturer_or_Applicable_GPO_Making_Payment_ID as bigint) as payer_id,
    Applicable_Manufacturer_or_Applicable_GPO_Making_Payment_Name            as payer_name,
    nullif(Applicable_Manufacturer_or_Applicable_GPO_Making_Payment_State, '')   as payer_state,
    nullif(Applicable_Manufacturer_or_Applicable_GPO_Making_Payment_Country, '') as payer_country,
    Submitting_Applicable_Manufacturer_or_Applicable_GPO_Name                as submitter_name,

    -- payment
    try_cast(Total_Amount_of_Payment_USDollars as decimal(18, 2))            as amount_usd,
    try_strptime(Date_of_Payment, '%m/%d/%Y')::date                          as payment_date,
    try_cast(Number_of_Payments_Included_in_Total_Amount as integer)         as payments_in_record,
    Form_of_Payment_or_Transfer_of_Value                                     as payment_form,
    Nature_of_Payment_or_Transfer_of_Value                                   as payment_nature,
    -- ISS-010: licence and acquisition deals dwarf everything else; reports split them out
    case Nature_of_Payment_or_Transfer_of_Value
        when 'Royalty or License' then 'royalty_or_licence'
        when 'Acquisitions'       then 'acquisition'
        else 'everyday'
    end                                                                      as nature_group,
    nullif(City_of_Travel, '')                                               as travel_city,
    nullif(State_of_Travel, '')                                              as travel_state,
    nullif(Country_of_Travel, '')                                            as travel_country,

    -- product (first of up to five)
    Related_Product_Indicator = 'Yes'                                        as is_product_related,
    nullif(Indicate_Drug_or_Biological_or_Device_or_Medical_Supply_1, '')    as product_type,
    nullif(Product_Category_or_Therapeutic_Area_1, '')                       as product_category,
    nullif(Name_of_Drug_or_Biological_or_Device_or_Medical_Supply_1, '')     as product_name,

    -- flags
    Physician_Ownership_Indicator = 'Yes'                                    as physician_has_ownership,
    nullif(Third_Party_Payment_Recipient_Indicator, '')                      as third_party_recipient,
    Charity_Indicator = 'Yes'                                                as is_charity,
    Dispute_Status_for_Publication = 'Yes'                                   as is_disputed,
    Delay_in_Publication_Indicator = 'Yes'                                   as is_publication_delayed,
    nullif(Contextual_Information, '')                                       as contextual_information,

    try_cast(Program_Year as integer)                                        as program_year,
    try_strptime(Payment_Publication_Date, '%m/%d/%Y')::date                 as publication_date,

    _source_file,
    _load_id
from src
