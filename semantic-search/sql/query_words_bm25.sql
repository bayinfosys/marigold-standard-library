-- The items that query_words finds, ranked by BM25: a word counts for more
-- when few items have it, for less each time it is repeated, and for less
-- in a long text. k1 is 1.2 and b is 0.75, the usual values.
WITH wanted AS (
    SELECT websearch_to_tsquery(:'language'::regconfig, :'keywords') AS query
),
terms AS (
    -- The words in the query, each quoted as a tsquery writes it.
    SELECT DISTINCT found[1] AS term,
           replace(replace(substr(found[1], 2, length(found[1]) - 2), '''''', ''''), '\\', '\') AS lexeme
    FROM wanted, regexp_matches(query::text, '(''([^'']|'''')+'')', 'g') AS found
),
totals AS MATERIALIZED (
    -- BM25 uses lengths only in proportion to each other, so characters
    -- do for words.
    SELECT count(*) AS items, avg(length(text)) AS length
    FROM items
    WHERE collection = :'collection' AND text <> ''
),
weights AS MATERIALIZED (       -- once, and not for each item
    SELECT lexeme, ln(1 + (totals.items - holding.items + 0.5) / (holding.items + 0.5)) AS weight
    FROM terms, totals, LATERAL (
        SELECT count(*) AS items
        FROM items
        WHERE collection = :'collection' AND words @@ term::tsquery
    ) AS holding
)
SELECT id, text, data, image_hash
FROM items, wanted, totals, LATERAL (
    SELECT sum(weight * times * 2.2 / (times + 1.2 * (0.25 + 0.75 * length(text) / totals.length))) AS score
    FROM unnest(words) AS word
    JOIN weights USING (lexeme), LATERAL (SELECT cardinality(word.positions) AS times) AS counted
) AS ranked
WHERE collection = :'collection'
  AND words @@ query
  AND (:'conditions' = '' OR data @@ NULLIF(:'conditions', '')::jsonpath)
ORDER BY score DESC NULLS LAST, id
LIMIT :'limit'::int;
