SELECT id, text, data, content_hash,
       CASE WHEN error IS NOT NULL THEN 'failed'
            WHEN embedding IS NULL THEN 'waiting'
            ELSE 'ready' END AS status,
       error
FROM items
WHERE collection = :'collection' AND id = :'id';
