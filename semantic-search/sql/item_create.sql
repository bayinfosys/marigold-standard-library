-- Creates an item, or updates the one with its id. What has not changed
-- keeps its embedding, and an update that brings no image keeps the
-- image that was there. image is base64.
INSERT INTO items (collection, id, text, data, content_hash, words, image_hash, image)
VALUES (:'collection', :'id', :'text', :'data'::jsonb, :'content_hash',
        to_tsvector(:'language'::regconfig, :'text'),
        NULLIF(:'image_hash', ''), decode(NULLIF(:'image', ''), 'base64'))
ON CONFLICT (collection, id) DO UPDATE SET
    text = excluded.text,
    data = excluded.data,
    content_hash = excluded.content_hash,
    words = excluded.words,
    embedding = CASE WHEN items.content_hash = excluded.content_hash THEN items.embedding END,
    image_hash = coalesce(excluded.image_hash, items.image_hash),
    image_embedding = CASE
        WHEN coalesce(excluded.image_hash, items.image_hash) = items.image_hash
        THEN items.image_embedding END,
    image = CASE
        WHEN excluded.image_hash IS NULL THEN items.image
        WHEN excluded.image_hash = items.image_hash AND items.image_embedding IS NOT NULL THEN NULL
        ELSE excluded.image END,
    error = NULL,
    updated_at = now();
