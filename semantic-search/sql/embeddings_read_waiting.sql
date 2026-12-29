-- The embeddings still to be made, oldest first: one for an item's text
-- and one for its image. The models that would not answer a moment ago
-- are left out. An image comes as base64.
SELECT type, model, collection, id, hash, input
FROM (
    SELECT 'text-embedding' AS type, model, collection, id, content_hash AS hash,
           text AS input, items.updated_at
    FROM items JOIN collections ON collections.name = items.collection
    WHERE waiting AND text <> '' AND embedding IS NULL
    UNION ALL
    SELECT 'image-embedding', image_model, collection, id, image_hash,
           translate(encode(image, 'base64'), E'\n', ''), items.updated_at
    FROM items JOIN collections ON collections.name = items.collection
    WHERE waiting AND image IS NOT NULL
) AS work
WHERE NOT :'resting'::jsonb ? (type || ' ' || model)
ORDER BY updated_at
LIMIT :'limit'::int;
