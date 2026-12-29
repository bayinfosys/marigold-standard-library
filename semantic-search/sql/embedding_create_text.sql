-- The hash and the model keep an answer from being stored once the text,
-- or the collection's model, is another. An item that failed waits for nothing
-- more, so its image is dropped.
UPDATE items
SET embedding = NULLIF(:'embedding', '')::vector,
    error = coalesce(NULLIF(:'error', ''), error),
    image = CASE WHEN :'error' = '' THEN image END
WHERE collection = :'collection' AND id = :'id' AND content_hash = :'hash'
  AND :'model' = (SELECT model FROM collections WHERE name = :'collection');
