SELECT name, model, language::text AS language, max_characters, required
FROM collections
ORDER BY name;
