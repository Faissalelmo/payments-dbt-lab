{# Fails for every row where the column is zero, negative or null. #}
{% test is_positive(model, column_name) %}
select * from {{ model }} where {{ column_name }} is null or {{ column_name }} <= 0
{% endtest %}
