{{ config(
    materialized='incremental',
    incremental_strategy='append',
    on_schema_change='fail',
    pre_hook="{{ delete_days_being_loaded() }}"
) }}

-- depends_on: {{ ref('stg_payments') }}

-- Fraud flags on each loaded day's payment attempts, failed ones included (gap G2). Limits are inclusive (G3).
-- R1 and R3 flag EVERY payment inside a qualifying window, not only the 5th (or 3rd) onwards (gap G1, finding P7).

with p as (
    select load_day, payment_id, card_id, merchant_id, created_at_utc, amount_eur_cents, card_country, ip_country
    from {{ ref('fct_payments') }}
    where load_day in (select distinct load_day from {{ ref('stg_payments') }})
      and is_file_day and payment_type = 'payment'
),

tiny as (
    select * from p where amount_eur_cents < 100
),

-- R1: any window [t, t + 10 min] starting at one of the card's payments that holds 5 or more payments
r1_windows as (
    select a.load_day, a.card_id, a.created_at_utc as starts_at
    from p a
    join p b on b.load_day = a.load_day and b.card_id = a.card_id
            and b.created_at_utc between a.created_at_utc and a.created_at_utc + interval 10 minute
    group by all
    having count(*) >= 5
),

-- R3: any window [t, t + 1 hour] of payments under 1 EUR holding 3 or more of them at 2 or more merchants
r3_windows as (
    select a.load_day, a.card_id, a.created_at_utc as starts_at
    from tiny a
    join tiny b on b.load_day = a.load_day and b.card_id = a.card_id
               and b.created_at_utc between a.created_at_utc and a.created_at_utc + interval 1 hour
    group by all
    having count(*) >= 3 and count(distinct b.merchant_id) >= 2
)

select distinct p.load_day, p.payment_id, 'R1 velocity' as rule
from r1_windows w
join p on p.load_day = w.load_day and p.card_id = w.card_id
      and p.created_at_utc between w.starts_at and w.starts_at + interval 10 minute

union all

select load_day, payment_id, 'R2 country mismatch' as rule
from p
where card_country <> ip_country and amount_eur_cents >= 50000

union all

select distinct t.load_day, t.payment_id, 'R3 card testing' as rule
from r3_windows w
join tiny t on t.load_day = w.load_day and t.card_id = w.card_id
           and t.created_at_utc between w.starts_at and w.starts_at + interval 1 hour
