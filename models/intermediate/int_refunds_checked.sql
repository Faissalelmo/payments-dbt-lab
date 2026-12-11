-- Refund checks (contract C8, gap G4): the original must be a known succeeded payment in the same currency,
-- and refunds may not add up to more than it. Refunds are counted in time order, so only the refund that pushes the
-- total over the payment, and later ones, are rejected; earlier refunds stay (finding P5).
-- Originals and earlier refunds can come from days loaded before: they are read from marts.fct_payments if it exists.

{%- set loaded = none if var('ignore_earlier_loads', false) else adapter.get_relation(database=this.database, schema='marts', identifier='fct_payments') %}

with batch_days as (
    select distinct load_day from {{ ref('stg_payments') }}
),

valid as (
    select * from {{ ref('int_payments_checked') }} where row_reason is null
),

earlier as (
    {% if loaded %}
    select payment_id, currency, payment_type, status, original_payment_id, amount_minor
    from {{ loaded }}
    where load_day not in (select load_day from batch_days)
    {% else %}
    select null::varchar as payment_id, null::varchar as currency, null::varchar as payment_type,
           null::varchar as status, null::varchar as original_payment_id, null::bigint as amount_minor
    where false
    {% endif %}
),

originals as (
    select payment_id, currency, amount_minor from valid
    where payment_type = 'payment' and status = 'succeeded'
    union all
    select payment_id, currency, amount_minor from earlier
    where payment_type = 'payment' and status = 'succeeded'
),

refunded_before as (
    select original_payment_id, sum(amount_minor) as minor
    from earlier
    where payment_type = 'refund' and status = 'succeeded'
    group by original_payment_id
),

refunds as (
    select
        r.load_day,
        r.line_no,
        r.original_payment_id,
        r.currency,
        coalesce(b.minor, 0) + sum(r.amount_minor) over (
            partition by r.original_payment_id
            order by r.created_at_utc, r.load_day, r.line_no
            rows between unbounded preceding and current row
        ) as refunded_so_far
    from valid r
    left join refunded_before b using (original_payment_id)
    where r.payment_type = 'refund' and r.status = 'succeeded'
)

select
    f.load_day,
    f.line_no,
    case
        when o.payment_id is null then 'refund of unknown payment'
        when o.currency <> f.currency then 'refund in another currency'
        when f.refunded_so_far > o.amount_minor then 'refund larger than payment'
    end as refund_reason
from refunds f
left join (select * from originals qualify row_number() over (partition by payment_id) = 1) o
    on o.payment_id = f.original_payment_id
