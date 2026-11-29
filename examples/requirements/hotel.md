# Hotel Reservation API

A small hotel takes room reservations. Use in-memory storage. The hotel has exactly these
rooms, present from the start: 101, 102 and 103 are "single" (80.00 a night), 201 and 202 are
"double" (120.00 a night).

## Data
A reservation has: id (server-assigned positive integer), room (a room number), check_in and
check_out (calendar dates, YYYY-MM-DD), guest (the signed-in user, set by the server), nights
(computed) and total_price (nights times the room's nightly price, computed by the server).

## Rules
- check_out must be after check_in, and a stay is at most 14 nights; otherwise 422.
- A room cannot have two reservations whose stays overlap. A new guest may check in on the day
  the previous guest checks out. A conflicting reservation gets 409.

## Endpoints
- GET /rooms lists the rooms. With optional check_in and check_out query dates (both or
  neither), it returns only the rooms free for that whole stay; 422 if only one is given or the
  range is invalid.
- POST /reservations books a room: 201; 404 for an unknown room; 409 if taken; 422 if invalid.
- GET /reservations lists the signed-in user's reservations only.
- GET /reservations/{id}: 200 for its guest; 403 for anyone else; 404 if unknown.
- DELETE /reservations/{id} cancels: 204 for its guest; 403 for anyone else; 404 if unknown.

## Authentication
Every endpoint requires a bearer token (EmberForge's standard test tokens); otherwise 401.
