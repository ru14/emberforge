<!-- Written by Muse Ember for the EmberForge scale run; not a customer document. -->

# Library Room Bookings API
For library patrons to book study and meeting rooms online, and library staff to view bookings. Uses in-memory storage, initially empty.

## Data
Booking record:
- `id`: string, server-set UUID
- `room`: string, required, one of `Study A`, `Study B`, `Meeting Room`, `Computer Lab`
- `booking_date`: string date `YYYY-MM-DD`, required, not in the past
- `start_time`: string time `HH:MM`, required
- `end_time`: string time `HH:MM`, required, after `start_time`
- `purpose`: string, required, 1-100 characters
- `attendees`: integer, required, 1-20
- `status`: string, server-set, `confirmed` on creation, or `cancelled`
- `created_by`: string, server-set from the authenticated user
- `created_at`: timestamp, server-set at creation

## Endpoints
- `POST /bookings` — Create a booking. Success: 201. Errors: 401 missing/invalid token, 422 invalid/missing fields, past date, or invalid duration, 409 overlapping booking or daily limit reached.
- `GET /bookings` — List the caller's bookings, optionally filtered by `room` and `booking_date`. Success: 200. Errors: 401.
- `GET /bookings/{id}` — Get one of the caller's bookings. Success: 200. Errors: 401, 403 booking belongs to another user, 404 not found.
- `DELETE /bookings/{id}` — Cancel a booking, setting `status` to `cancelled`. Success: 200. Errors: 401, 403 booking belongs to another user, 404 not found, 409 already cancelled or booking date is in the past.

## Rules
- A room cannot have overlapping `confirmed` bookings on the same date; overlapping requests get 409. Cancelled bookings do not block a room.
- Each booking must last between 30 minutes and 3 hours; otherwise 422.
- A user may have at most 2 `confirmed` bookings per day; a third gets 409.
- Only the creator can view or cancel their booking.

## Authentication
All endpoints require a bearer token using EmberForge's standard test tokens. Missing or wrong tokens get 401. Records belong to the user who created them, as shown by `created_by`.
