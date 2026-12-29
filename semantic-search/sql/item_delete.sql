DELETE FROM items WHERE collection = :'collection' AND id = :'id' RETURNING id;
