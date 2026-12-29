-- The items that contain every word, best first. Words match in any form:
-- contract finds contracts. "quoted words" match as a phrase, or gives a
-- choice, and - leaves a word out.
SELECT id, text, data, image_hash
FROM items, websearch_to_tsquery(:'language'::regconfig, :'keywords') AS wanted
WHERE collection = :'collection'
  AND words @@ wanted
  AND (:'conditions' = '' OR data @@ NULLIF(:'conditions', '')::jsonpath)
ORDER BY ts_rank_cd(words, wanted) DESC, id
LIMIT :'limit'::int;
