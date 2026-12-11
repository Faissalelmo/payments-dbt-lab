{# Schemas are named exactly as configured (staging, intermediate, marts, reference), not prefixed with the target schema. #}
{% macro generate_schema_name(custom_schema_name, node) -%}
    {{ custom_schema_name if custom_schema_name else target.schema }}
{%- endmacro %}


{# The file pattern of one input file for the day(s) being loaded. #}
{% macro raw_file(name) -%}
    {{ var('raw_dir') }}/{{ var('day') }}/{{ name }}.csv
{%- endmacro %}


{# The day folder a file came from: .../2026-12-07/payments.csv -> 2026-12-07 #}
{% macro load_day_from_path(column) -%}
    cast(regexp_extract(replace({{ column }}, '\', '/'), '([0-9]{4}-[0-9]{2}-[0-9]{2})/[^/]+$', 1) as date)
{%- endmacro %}


{# Contract C5 / gap G6: only digits, optionally a point and decimals. No exponent, sign, spaces or lone point. #}
{% macro is_plain_amount(column) -%}
    coalesce(regexp_full_match({{ column }}, '[0-9]+(\.[0-9]+)?'), false)
{%- endmacro %}


{# Contract C6 / gap G5: ISO 8601 with an offset (Z or +hh:mm). A timestamp without an offset is rejected. #}
{% macro has_utc_offset(column) -%}
    coalesce(regexp_full_match({{ column }}, '[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}(:[0-9]{2}(\.[0-9]{1,6})?)?(Z|[+-][0-9]{2}:?[0-9]{2})'), false)
{%- endmacro %}


{# Contract C13 / gap G7: the bank's fee is 1.4% of the gross, rounded half to even, plus 25 minor units; 0 for refunds. #}
{% macro expected_fee_minor(gross_minor) -%}
    case when {{ gross_minor }} > 0
         then cast(round_even(cast({{ gross_minor }} as decimal(38, 4)) * 0.014, 0) as bigint) + 25
         else 0 end
{%- endmacro %}


{# Incremental models hold every loaded day; a load first removes what an earlier load of the same day(s) wrote,
   so running a day again replaces it instead of adding to it (contract C2). #}
{% macro delete_days_being_loaded(day_column='load_day') -%}
    {% if is_incremental() %}
        delete from {{ this }}
        where {{ day_column }} in (select distinct load_day from {{ ref('stg_payments') }})
    {% endif %}
{%- endmacro %}
