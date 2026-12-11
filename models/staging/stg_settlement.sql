-- settlement.csv: the bank's file, typed. A value that is not a whole number stops the load (cast error).
-- depends_on: {{ ref('stg_file_headers') }}

select
    {{ load_day_from_path('filename') }} as load_day,
    bank_ref,
    payment_id,
    currency,
    cast(gross_minor as bigint) as gross_minor,
    cast(fee_minor as bigint) as fee_minor,
    cast(net_minor as bigint) as net_minor
from {{ source('raw', 'settlement') }}
