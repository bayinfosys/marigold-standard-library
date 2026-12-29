-- Run each time the application starts, on a new database or one made by
-- an earlier version.

CREATE TABLE IF NOT EXISTS collections (
    name            text PRIMARY KEY,
    model           text NOT NULL,
    language        regconfig NOT NULL,          -- how words are reduced to their stems
    max_characters  int NOT NULL,
    required        jsonb NOT NULL,              -- field -> type
    created_at      timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE collections ADD COLUMN IF NOT EXISTS image_model text;

CREATE TABLE IF NOT EXISTS items (
    collection    text NOT NULL REFERENCES collections ON DELETE CASCADE,
    id            text NOT NULL,
    text          text NOT NULL,                 -- empty when there is only an image
    data          jsonb NOT NULL,
    content_hash  text NOT NULL,
    words         tsvector NOT NULL,
    embedding     vector,                        -- null until the model has answered
    error         text,                          -- why it never will
    updated_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (collection, id)
);

ALTER TABLE items ADD COLUMN IF NOT EXISTS image_hash text;
ALTER TABLE items ADD COLUMN IF NOT EXISTS image_embedding vector;

-- An image is here from when it is sent until it is embedded.
ALTER TABLE items ADD COLUMN IF NOT EXISTS image bytea;

ALTER TABLE items ADD COLUMN IF NOT EXISTS waiting boolean GENERATED ALWAYS AS (
    error IS NULL AND ((text <> '' AND embedding IS NULL) OR image IS NOT NULL)
) STORED;

CREATE INDEX IF NOT EXISTS items_words ON items USING gin (words);
CREATE INDEX IF NOT EXISTS items_data ON items USING gin (data jsonb_path_ops);
DROP INDEX IF EXISTS items_waiting;
CREATE INDEX IF NOT EXISTS items_waiting_since ON items (updated_at) WHERE waiting;
