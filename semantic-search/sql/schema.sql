-- Run each time the application starts.

CREATE TABLE IF NOT EXISTS collections (
    name            text PRIMARY KEY,
    model           text NOT NULL,
    language        regconfig NOT NULL,          -- how words are reduced to their stems
    max_characters  int NOT NULL,
    required        jsonb NOT NULL,              -- field -> type
    created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS items (
    collection    text NOT NULL REFERENCES collections ON DELETE CASCADE,
    id            text NOT NULL,
    text          text NOT NULL,
    data          jsonb NOT NULL,
    content_hash  text NOT NULL,
    words         tsvector NOT NULL,
    embedding     vector,                        -- null until the model has answered
    error         text,                          -- why it never will
    updated_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (collection, id)
);

CREATE INDEX IF NOT EXISTS items_words ON items USING gin (words);
CREATE INDEX IF NOT EXISTS items_data ON items USING gin (data jsonb_path_ops);
CREATE INDEX IF NOT EXISTS items_waiting ON items (updated_at)
    WHERE embedding IS NULL AND error IS NULL;
