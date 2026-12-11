{{ config(
    materialized='incremental',
    incremental_strategy='append',
    on_schema_change='fail',
    pre_hook="{{ delete_days_being_loaded() }}"
) }}

-- depends_on: {{ ref('stg_payments') }}

-- Clean payments and refunds: each valid row once, amounts in integer minor units and in euro cents, time in UTC.
-- Incremental: a load adds the day(s) being loaded and first removes what an earlier load of those days wrote.

select
    load_day,
    cast(created_at_utc as date) as day,                 -- C11 / G8: the UTC day of the moment
    (cast(created_at_utc as date) = load_day) as is_file_day,
    payment_id,
    created_at_utc,
    merchant_id,
    card_id,
    card_country,
    ip_country,
    currency,
    amount_minor,
    amount_eur_cents_if_clean as amount_eur_cents,
    payment_type,
    original_payment_id,
    status
from {{ ref('int_payments_decided') }}
where reason is null
