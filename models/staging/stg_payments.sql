-- payments.csv as delivered: every row, as text, with the day folder it came from and its line number.
-- Columns are picked by name; an extra column in the file is ignored.
-- depends_on: {{ ref('stg_file_headers') }}
--
-- Line numbers: row_number() OVER () keeps the order DuckDB read the rows in (insertion order is preserved), so it is
-- numbered across all files first, then restarted per file. Numbering with PARTITION BY filename directly is NOT
-- stable on several threads: a first version did that, and a rerun gave the same rejected rows different line
-- numbers (caught by test_c2_running_the_day_again_changes_nothing). pytests check line_no against the file itself.

with read_order as (
    select *, row_number() over () as read_no
    from {{ source('raw', 'payments') }}
)

select
    {{ load_day_from_path('filename') }} as load_day,
    read_no - min(read_no) over (partition by filename) + 1 as line_no,
    payment_id,
    created_at,
    merchant_id,
    card_id,
    card_country,
    ip_country,
    amount,
    currency,
    "type" as payment_type,
    original_payment_id,
    status
from read_order
