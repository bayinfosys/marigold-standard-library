-- Returns nothing when there is a collection of that name.
INSERT INTO collections (name, model, image_model, language, max_characters, required)
VALUES (:'name', :'model', NULLIF(:'image_model', ''), :'language'::regconfig,
        :'max_characters'::int, :'required'::jsonb)
ON CONFLICT (name) DO NOTHING
RETURNING name;
