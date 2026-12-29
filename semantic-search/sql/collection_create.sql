-- Returns nothing when there is a collection of that name.
INSERT INTO collections (name, model, language, max_characters, required)
VALUES (:'name', :'model', :'language'::regconfig, :'max_characters'::int, :'required'::jsonb)
ON CONFLICT (name) DO NOTHING
RETURNING name;
