-- Every row of the day's file once, with its final decision: a reason (rejected) or none (clean), and for clean
-- rows the euro value. Contract C1: raw rows = clean rows + rejected rows, nothing disappears.

with checked as (
    select * from {{ ref('int_payments_checked') }}
),

refunds as (
    select * from {{ ref('int_refunds_checked') }}
),

fx as (
    select * from {{ ref('stg_fx_rates') }}
)

select
    c.*,
    coalesce(
        c.row_reason,
        r.refund_reason,
        case when fx.eur_per_unit is null then 'no fx rate for the currency' end
    ) as reason,
    -- C10: amount x rate x 100, rounded half to even (finding P3: the first pipeline rounded half away from zero)
    cast(round_even(try_cast(c.amount as decimal(38, 3)) * fx.eur_per_unit * 100, 0) as bigint) as amount_eur_cents_if_clean
from checked c
left join refunds r on r.load_day = c.load_day and r.line_no = c.line_no
left join fx on fx.load_day = c.load_day and fx.currency = c.currency and c.row_reason is null
