-- The hash keeps an answer for a text that has since been replaced from
-- being stored with the new one.
UPDATE items
SET embedding = NULLIF(:'embedding', '')::vector, error = NULLIF(:'error', '')
WHERE collection = :'collection' AND id = :'id' AND content_hash = :'content_hash';
