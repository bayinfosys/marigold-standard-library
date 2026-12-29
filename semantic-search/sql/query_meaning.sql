-- The items nearest to a vector, nearest first. distance is the cosine
-- distance: 0 is the same direction, 1 is unrelated.
SELECT id, text, data, embedding <=> :'embedding'::vector AS distance
FROM items
WHERE collection = :'collection'
  AND embedding IS NOT NULL
  AND (:'conditions' = '' OR data @@ NULLIF(:'conditions', '')::jsonpath)
ORDER BY distance, id
LIMIT :'limit'::int;
