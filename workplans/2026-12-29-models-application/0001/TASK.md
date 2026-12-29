# Tests, and the registry

Effects:

- `pytest` checks the models application with no platform or containers
- every push runs the tests and builds the registry; a `v*` tag
  publishes it at stdlib.marigold.run
- README.md says what the library holds and what belongs in it

Depends: 0000
Change: feat
Audience: users
