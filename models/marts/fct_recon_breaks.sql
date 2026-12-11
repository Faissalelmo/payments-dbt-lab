{{ config(
    materialized='incremental',
    incremental_strategy='append',
    on_schema_change='fail',
    pre_hook="{{ delete_days_being_loaded() }}"
) }}

-- depends_on: {{ ref('stg_payments') }}

-- Reconciliation of each loaded day with the bank's file of that day (contract C12, C13).
-- "Our side" is the clean rows OF THAT FILE whose UTC day is the file's day. Rows of another day inside a file keep
-- their own day but are never part of this day's reconciliation (gap G8), and rows delivered in a later file are
-- never pulled in: re-running a day gives the same breaks whatever was loaded since (finding P6).

with days as (
    select distinct load_day from {{ ref('stg_payments') }}
),

ours as (
    select
        load_day,
        payment_id,
        case when payment_type = 'refund' then -amount_minor else amount_minor end as minor,
        status
    from {{ ref('fct_payments') }}
    where load_day in (select load_day from days) and is_file_day
),

bank as (
    select * from {{ ref('fct_settlement') }}
    where load_day in (select load_day from days)
),

matched as (
    select
        coalesce(o.load_day, b.load_day) as load_day,
        coalesce(o.payment_id, b.payment_id) as payment_id,
        o.minor as ours_minor,
        o.status,
        b.payment_id as bank_payment_id,
        b.gross_minor,
        b.fee_minor,
        b.net_minor
    from ours o
    full outer join bank b on b.load_day = o.load_day and b.payment_id = o.payment_id
),

amount_breaks as (
    select
        load_day,
        payment_id,
        case
            when bank_payment_id is null then 'missing in bank'
            when ours_minor is null then 'missing in our data'
            when status <> 'succeeded' then 'bank settled a failed payment'
            else 'amount differs'
        end as kind,
        ours_minor as expected_minor,
        gross_minor as bank_minor
    from matched
    where (bank_payment_id is null and status = 'succeeded')
       or (bank_payment_id is not null and (ours_minor is null or status <> 'succeeded' or ours_minor <> gross_minor))
),

-- C13 / G7 (finding P4: the first pipeline never checked the fee). Checked on rows that match on amount.
fee_breaks as (
    select load_day, payment_id, 'fee differs' as kind,
           {{ expected_fee_minor('gross_minor') }} as expected_minor, fee_minor as bank_minor
    from matched
    where status = 'succeeded' and ours_minor = gross_minor
      and fee_minor <> {{ expected_fee_minor('gross_minor') }}
    union all
    select load_day, payment_id, 'net differs' as kind,
           gross_minor - fee_minor as expected_minor, net_minor as bank_minor
    from matched
    where status = 'succeeded' and ours_minor = gross_minor
      and net_minor <> gross_minor - fee_minor
)

select * from amount_breaks
union all
select * from fee_breaks
