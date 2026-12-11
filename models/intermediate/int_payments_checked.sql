-- Every row of the day's payments file with the result of the row checks (contract C3 to C7).
-- `reason` is the first check that failed, or null. Refund checks that need other rows come next, in int_refunds_checked.

with raw as (
    select raw.*, cur.exponent, cur.minor_per_major
    from {{ ref('stg_payments') }} raw
    left join {{ ref('currencies') }} cur on cur.currency = raw.currency   -- exact match: 'eur' is not a currency (C4)
),

with_counts as (
    select
        raw.*,
        -- C7: exact copies of a row, and different rows that share a payment_id, within one file
        row_number() over (
            partition by load_day, payment_id, created_at, merchant_id, card_id, card_country, ip_country,
                         amount, currency, payment_type, original_payment_id, status
            order by line_no
        ) as copy_no,
        count(distinct md5(concat_ws('|',
            coalesce(created_at, '<null>'), coalesce(merchant_id, '<null>'), coalesce(card_id, '<null>'),
            coalesce(card_country, '<null>'), coalesce(ip_country, '<null>'), coalesce(amount, '<null>'),
            coalesce(currency, '<null>'), coalesce(payment_type, '<null>'), coalesce(original_payment_id, '<null>'),
            coalesce(status, '<null>')
        ))) over (partition by load_day, payment_id) as versions
    from raw
),

checked as (
    select
        *,
        case
            when versions > 1 then 'conflicting duplicate'
            when copy_no > 1 then 'duplicate'
            when coalesce(card_id, '') = '' then 'missing card'
            when exponent is null then 'unknown currency'
            when regexp_full_match(coalesce(amount, ''), '-[0-9]+(\.[0-9]+)?') then 'amount not positive'
            when not {{ is_plain_amount('amount') }} then 'amount is not a number'
            when try_cast(amount as decimal(38, 3)) is null then 'amount is not a number'
            when try_cast(amount as decimal(38, 3)) <= 0 then 'amount not positive'
            when length(split_part(amount, '.', 2)) > exponent then 'too many decimals'
            when not {{ has_utc_offset('created_at') }} then 'bad timestamp'
            when try_cast(created_at as timestamptz) is null then 'bad timestamp'
            when payment_type not in ('payment', 'refund') or payment_type is null then 'unknown type'
            when status not in ('succeeded', 'failed') or status is null then 'unknown status'
            when payment_type = 'refund' and coalesce(original_payment_id, '') = '' then 'refund without payment'
            when payment_type = 'payment' and coalesce(original_payment_id, '') <> '' then 'payment with an original payment'
        end as row_reason
    from with_counts
)

select
    load_day,
    line_no,
    payment_id,
    created_at,
    merchant_id,
    card_id,
    card_country,
    ip_country,
    amount,
    currency,
    payment_type,
    nullif(original_payment_id, '') as original_payment_id,
    status,
    row_reason,
    -- values for valid rows only (null otherwise)
    case when row_reason is null
         then cast(try_cast(created_at as timestamptz) at time zone 'UTC' as timestamp) end as created_at_utc,
    case when row_reason is null
         then cast(try_cast(amount as decimal(38, 3)) * minor_per_major as bigint) end as amount_minor   -- C9: exact
from checked
