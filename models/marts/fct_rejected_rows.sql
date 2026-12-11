{{ config(
    materialized='incremental',
    incremental_strategy='append',
    on_schema_change='fail',
    pre_hook="{{ delete_days_being_loaded() }}"
) }}

-- depends_on: {{ ref('stg_payments') }}

-- Rejected rows of the payments file, each with the reason, and the row as it was delivered.

select
    load_day,
    line_no,
    payment_id,
    reason,
    created_at,
    merchant_id,
    card_id,
    card_country,
    ip_country,
    amount,
    currency,
    payment_type,
    original_payment_id,
    status
from {{ ref('int_payments_decided') }}
where reason is not null
