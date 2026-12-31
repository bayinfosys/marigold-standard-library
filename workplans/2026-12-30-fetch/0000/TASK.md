# The fetch application

`POST /apps/fetch/api/fetch` returns a file from the first of several
https addresses that works, checked against a sha256.

Effects:

- a file is passed on as it arrives, and none is stored
- when no address works, the answer has the reason for each
- a file with another sha256 never arrives whole

Change: feat
Audience: users
