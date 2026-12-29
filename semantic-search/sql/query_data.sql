-- The items that meet the conditions, in order of id.
SELECT id, text, data
FROM items
WHERE collection = :'collection'
  AND (:'conditions' = '' OR data @@ NULLIF(:'conditions', '')::jsonpath)
ORDER BY id
LIMIT :'limit'::int;
