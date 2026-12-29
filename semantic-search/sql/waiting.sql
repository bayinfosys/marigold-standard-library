-- Items with no embedding yet, oldest first, leaving out the models that
-- would not answer a moment ago.
SELECT collection, id, text, content_hash, model
FROM items JOIN collections ON collections.name = items.collection
WHERE embedding IS NULL AND error IS NULL
  AND NOT :'resting'::jsonb ? model
ORDER BY updated_at
LIMIT :'limit'::int;
