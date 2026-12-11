{# Fails for every row where the list column is not empty. #}
{% test list_is_empty(model, column_name) %}
select * from {{ model }} where len({{ column_name }}) > 0
{% endtest %}
