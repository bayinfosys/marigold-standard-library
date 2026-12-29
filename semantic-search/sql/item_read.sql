SELECT id, text, data, content_hash, image_hash,
       CASE WHEN error IS NOT NULL THEN 'failed'
            WHEN waiting THEN 'waiting'
            ELSE 'ready' END AS status,
       error
FROM items
WHERE collection = :'collection' AND id = :'id';
