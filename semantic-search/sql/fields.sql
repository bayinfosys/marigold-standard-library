-- The fields in a collection's data: one row for each field and type.
-- The values in a list are counted one by one.
WITH field_values AS (
    SELECT id, key, element AS value, jsonb_typeof(element) AS type
    FROM items,
         jsonb_each(data) AS fields (key, value),
         jsonb_array_elements(
             CASE jsonb_typeof(value) WHEN 'array' THEN value ELSE jsonb_build_array(value) END
         ) AS element
    WHERE collection = :'collection'
), counted AS (
    SELECT key, type, value, count(DISTINCT id) AS items,
           row_number() OVER (PARTITION BY key, type ORDER BY count(DISTINCT id) DESC, value) AS place
    FROM field_values
    GROUP BY key, type, value
), coverage AS (
    SELECT key, type, count(DISTINCT id) AS items
    FROM field_values
    GROUP BY key, type
)
SELECT key AS name, type, coverage.items,
       count(*)                                    AS distinct_values,
       (array_agg(value ORDER BY value))[1]        AS lowest,
       (array_agg(value ORDER BY value DESC))[1]   AS highest,
       jsonb_agg(jsonb_build_object('value', value, 'items', counted.items) ORDER BY place)
           FILTER (WHERE place <= :'commonest'::int) AS commonest
FROM counted JOIN coverage USING (key, type)
GROUP BY key, type, coverage.items
ORDER BY key, type;
