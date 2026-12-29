-- The items that meet the conditions, in order of id.
SELECT id, text, data, image_hash
FROM items
WHERE collection = :'collection'
  AND (:'conditions' = '' OR data @@ NULLIF(:'conditions', '')::jsonpath)
ORDER BY id
LIMIT :'limit'::int;
