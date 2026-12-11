-- Contract C8: in the clean data, the succeeded refunds of a payment never add up to more than the payment,
-- and are in the same currency. Checked across every loaded day.

with refunds as (
    select original_payment_id, currency, sum(amount_minor) as refunded
    from {{ ref('fct_payments') }}
    where payment_type = 'refund' and status = 'succeeded'
    group by original_payment_id, currency
)

select r.original_payment_id, r.currency, r.refunded, p.currency as payment_currency, p.amount_minor as paid
from refunds r
left join {{ ref('fct_payments') }} p
    on p.payment_id = r.original_payment_id and p.payment_type = 'payment' and p.status = 'succeeded'
where p.payment_id is null or p.currency <> r.currency or r.refunded > p.amount_minor
