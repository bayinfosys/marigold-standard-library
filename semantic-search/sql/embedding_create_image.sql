-- The image is dropped here, whether or not the model could embed it.
UPDATE items
SET image_embedding = NULLIF(:'embedding', '')::vector, error = coalesce(NULLIF(:'error', ''), error),
    image = NULL
WHERE collection = :'collection' AND id = :'id' AND image_hash = :'hash';
