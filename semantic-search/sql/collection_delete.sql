-- Its items go with it.
DELETE FROM collections WHERE name = :'name' RETURNING name;
