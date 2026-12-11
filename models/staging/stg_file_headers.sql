-- One row per input file: are the agreed columns all there? (contract C19, finding P8)
-- Order does not matter (files are read by name). A missing or renamed column stops the load: the test on
-- `missing_columns` fails, and dbt build skips everything downstream. An extra column is only a warning.

with files as (
    select
        replace(filename, '\', '/') as file_path,
        regexp_extract(replace(filename, '\', '/'), '([a-z_]+)\.csv$', 1) as file,
        {{ load_day_from_path('filename') }} as load_day,
        -- first line, without a byte order mark, carriage return or quotes
        list_transform(
            string_split(regexp_replace(split_part(content, chr(10), 1), '[\x{FEFF}\r"]', '', 'g'), ','),
            lambda c: trim(c)
        ) as header
    from {{ source('raw', 'file_text') }}
),

agreed as (
    select file, list(column_name order by column_name) as agreed_columns
    from {{ ref('file_columns') }}
    group by file
)

select
    f.file_path,
    f.file,
    f.load_day,
    f.header,
    list_filter(a.agreed_columns, lambda c: not list_contains(f.header, c)) as missing_columns,
    list_filter(f.header, lambda c: not list_contains(a.agreed_columns, c)) as extra_columns
from files f
join agreed a using (file)
