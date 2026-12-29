-- Takes the embeddings of a collection's texts away, so that they are made
-- again by its present model.
UPDATE items
SET embedding = NULL, error = NULL
WHERE collection = :'collection' AND text <> '';
