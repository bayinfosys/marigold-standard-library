-- Text that has not changed keeps its embedding.
INSERT INTO items (collection, id, text, data, content_hash, words)
VALUES (:'collection', :'id', :'text', :'data'::jsonb, :'content_hash',
        to_tsvector(:'language'::regconfig, :'text'))
ON CONFLICT (collection, id) DO UPDATE SET
    text = excluded.text,
    data = excluded.data,
    content_hash = excluded.content_hash,
    words = excluded.words,
    embedding = CASE WHEN items.content_hash = excluded.content_hash THEN items.embedding END,
    error = NULL,
    updated_at = now();
