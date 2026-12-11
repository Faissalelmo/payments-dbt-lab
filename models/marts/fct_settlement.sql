{{ config(
    materialized='incremental',
    incremental_strategy='append',
    on_schema_change='fail',
    pre_hook="{{ delete_days_being_loaded() }}"
) }}

-- The bank's settlement files, every loaded day.
-- depends_on: {{ ref('stg_payments') }}

select load_day, bank_ref, payment_id, currency, gross_minor, fee_minor, net_minor
from {{ ref('stg_settlement') }}
