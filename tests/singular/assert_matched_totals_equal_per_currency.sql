-- Contract C14: per day and currency, the rows matched with the bank (no break) add up to the same amount on both sides.

with matched as (
    select
        p.load_day,
        p.currency,
        case when p.payment_type = 'refund' then -p.amount_minor else p.amount_minor end as ours_minor,
        s.gross_minor as bank_minor
    from {{ ref('fct_payments') }} p
    join {{ ref('fct_settlement') }} s on s.load_day = p.load_day and s.payment_id = p.payment_id
    where p.is_file_day and p.status = 'succeeded'
      and not exists (
          select 1 from {{ ref('fct_recon_breaks') }} b
          where b.load_day = p.load_day and b.payment_id = p.payment_id
      )
)

select load_day, currency, sum(ours_minor) as ours, sum(bank_minor) as bank
from matched
group by load_day, currency
having sum(ours_minor) <> sum(bank_minor)
