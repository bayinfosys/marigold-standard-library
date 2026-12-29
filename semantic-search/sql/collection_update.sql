UPDATE collections
SET model = :'model', image_model = NULLIF(:'image_model', ''),
    max_characters = :'max_characters'::int, required = :'required'::jsonb
WHERE name = :'name';
