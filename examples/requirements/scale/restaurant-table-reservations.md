<!-- Written by Muse Ember for the EmberForge scale run; not a customer document. -->

# Restaurant Table Reservations API
Restaurant staff and customers use it to create, view, change, and cancel table reservations. Use in-memory storage, initially empty.

## Data
Reservation record:
- `id`: string, server-set UUID
- `owner_id`: string, server-set from the authenticated user
- `guest_name`: string, 1-80 characters, required
- `party_size`: integer, 1-12, required
- `table_number`: integer, 1-20, required
- `reservation_time`: ISO 8601 datetime string, required, must be in the future
- `status`: string, `confirmed` or `cancelled`, default `confirmed`, server-set on creation
- `created_at`, `updated_at`: ISO 8601 datetime strings, server-set

## Endpoints
- `POST /reservations` — Create a reservation. Success: 201. Errors: 401 missing/invalid token, 409 table already booked at that time, 422 invalid or missing fields.
- `GET /reservations` — List the caller's reservations. Success: 200. Errors: 401 missing/invalid token.
- `GET /reservations/{id}` — Get one reservation. Success: 200. Errors: 401 missing/invalid token, 403 not the owner, 404 not found.
- `PATCH /reservations/{id}` — Update `guest_name`, `party_size`, `table_number`, or `reservation_time`. Success: 200. Errors: 401 missing/invalid token, 403 not the owner, 404 not found, 409 table already booked at that time, 422 invalid fields.
- `DELETE /reservations/{id}` — Cancel a reservation by setting `status` to `cancelled`. Success: 200. Errors: 401 missing/invalid token, 403 not the owner, 404 not found.

## Rules
1. A table cannot have two `confirmed` reservations at the same `reservation_time`; the second request gets 409.
2. Only the owner can view, update, or cancel a reservation; other users get 403.
3. A `cancelled` reservation cannot be updated; attempts get 422.
4. `party_size` must be 1-12 and `reservation_time` must be in the future; violations get 422.

## Authentication
All endpoints require a bearer token using EmberForge's standard test tokens. Missing or wrong tokens get 401. Records belong to the user who created them, as shown by `owner_id`.
