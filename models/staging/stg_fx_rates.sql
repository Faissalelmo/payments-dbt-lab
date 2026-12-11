-- fx_rates.csv: euro value of one unit of each currency, for the day of the file.
-- depends_on: {{ ref('stg_file_headers') }}

select
    {{ load_day_from_path('filename') }} as load_day,
    currency,
    cast(eur_per_unit as decimal(18, 8)) as eur_per_unit
from {{ source('raw', 'fx_rates') }}
