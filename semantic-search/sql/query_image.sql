-- The items whose images are nearest to a vector, nearest first. The vector
-- is an image's, or a text's from the text side of the same model.
SELECT id, text, data, image_hash, image_embedding <=> :'embedding'::vector AS image_distance
FROM items
WHERE collection = :'collection'
  AND image_embedding IS NOT NULL
  AND (:'conditions' = '' OR data @@ NULLIF(:'conditions', '')::jsonpath)
ORDER BY image_distance, id
LIMIT :'limit'::int;
