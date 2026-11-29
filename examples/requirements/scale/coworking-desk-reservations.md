<!-- Written by Muse Ember for the EmberForge scale run; not a customer document. -->

# Coworking Desk Reservations API
For coworking members to reserve desks by date and time, and view or cancel their own reservations. Use in-memory storage, initially empty.

## Data
Each reservation has:
- `id`: string, server-set UUID
- `user_id`: string, server-set from the bearer token
- `desk_id`: string, required, 1-20 characters, e.g. `A1`
- `date`: string, required, `YYYY-MM-DD`, not in the past
- `start_time`: string, required, `HH:MM` 24-hour
- `end_time`: string, required, `HH:MM` 24-hour, after `start_time`
- `status`: string, server-set, default `confirmed`, allowed `confirmed` or `cancelled`
- `created_at`: string, server-set ISO 8601 timestamp

## Endpoints
- `POST /reservations` — Create a reservation for the token user. Success: 201. Errors: 401 missing/invalid token, 422 invalid/missing fields, past date, or end not after start, 409 overlapping confirmed reservation for same desk and date.
- `GET /reservations` — List only the token user's reservations. Success: 200. Errors: 401 missing/invalid token.
- `GET /reservations/{id}` — Get one reservation. Success: 200. Errors: 401 missing/invalid token, 403 owned by another user, 404 not found.
- `PATCH /reservations/{id}/cancel` — Cancel a reservation, setting `status` to `cancelled`. Success: 200. Errors: 401 missing/invalid token, 403 owned by another user, 404 not found, 409 already cancelled.

## Rules
- A desk cannot have overlapping confirmed reservations on the same date; cancelled reservations do not block new bookings.
- A reservation must be on one day and at most 8 hours long; longer or invalid times return 422.
- Only the owner can view or cancel a reservation; other users get 403.
- Cancelling is final: a cancelled reservation cannot be cancelled again and returns 409.

## Authentication
All endpoints require `Authorization: Bearer <token>` using EmberForge's standard test tokens. Missing or wrong tokens return 401. Records belong to the user who created them, identified by `user_id` from the token.
