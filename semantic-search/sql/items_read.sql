-- One page of a collection's items, in order of id: those after the last
-- id of the page before.
SELECT id, text, data, image_hash,
       CASE WHEN error IS NOT NULL THEN 'failed'
            WHEN waiting THEN 'waiting'
            ELSE 'ready' END AS status,
       error, updated_at
FROM items
WHERE collection = :'collection' AND id > :'after'
ORDER BY id
LIMIT :'limit'::int;
