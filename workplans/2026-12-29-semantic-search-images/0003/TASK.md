# Collections can be updated

Effects:

- `PATCH /collections/{name}` changes the models, `max_characters` and
  `required`
- another `model` has every text embedded again in the background
- `image_model` cannot change while a collection has images, since they
  are not kept
- the README says that storing items never waits for the model

Depends: 0001
Change: feat
Audience: users
