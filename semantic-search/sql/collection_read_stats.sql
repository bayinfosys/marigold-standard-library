-- Sizes are what the collection's own rows take. The indexes are shared
-- by every collection, and index_bytes is their size in all.
SELECT count(*)                                                       AS items,
       count(*) FILTER (WHERE NOT waiting AND error IS NULL)          AS ready,
       count(*) FILTER (WHERE waiting)                                AS waiting,
       count(error)                                                   AS failed,
       count(*) FILTER (WHERE text <> '')                             AS texts,
       count(image_hash)                                              AS images,
       max(vector_dims(embedding))                                    AS dimensions,
       max(vector_dims(image_embedding))                              AS image_dimensions,
       coalesce(sum(pg_column_size(text) + pg_column_size(data)), 0)  AS content_bytes,
       coalesce(sum(coalesce(pg_column_size(embedding), 0)
                    + coalesce(pg_column_size(image_embedding), 0)), 0) AS vector_bytes,
       pg_indexes_size('items')                                       AS index_bytes,
       max(updated_at)                                                AS updated_at
FROM items
WHERE collection = :'collection';
