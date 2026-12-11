-- Contract C1: every row of the loaded file(s) ends up exactly once, clean or rejected. Nothing disappears.
-- Returns the days where raw rows <> clean rows + rejected rows.

with raw as (
    select load_day, count(*) as n from {{ ref('stg_payments') }} group by load_day
),
clean as (
    select load_day, count(*) as n from {{ ref('fct_payments') }} group by load_day
),
rejected as (
    select load_day, count(*) as n from {{ ref('fct_rejected_rows') }} group by load_day
)

select raw.load_day, raw.n as raw_rows, coalesce(clean.n, 0) as clean_rows, coalesce(rejected.n, 0) as rejected_rows
from raw
left join clean using (load_day)
left join rejected using (load_day)
where raw.n <> coalesce(clean.n, 0) + coalesce(rejected.n, 0)
