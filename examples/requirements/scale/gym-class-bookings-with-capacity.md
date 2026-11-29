<!-- Written by Muse Ember for the EmberForge scale run; not a customer document. -->

# Gym Class Bookings API
For gym members and instructors to create classes and book places in them. Use in-memory storage, initially empty.

## Data
- **Class:** `id` (server-set UUID), `name` (string, 1-80 chars, required), `startsAt` (ISO 8601 datetime, required, must be in future), `capacity` (integer, 1-50, required), `ownerId` (server-set from token), `createdAt` (server-set timestamp).
- **Booking:** `id` (server-set UUID), `classId` (UUID, required), `userId` (server-set from token), `status` (server-set: `confirmed` or `cancelled`), `createdAt` (server-set timestamp).

## Endpoints
- `POST /classes` — Create a class. Success: 201. Errors: 401 missing/invalid token, 422 invalid fields.
- `GET /classes` — List all classes. Success: 200. Errors: 401.
- `GET /classes/{id}` — Get one class. Success: 200. Errors: 401, 404 class not found.
- `POST /classes/{id}/bookings` — Book the caller into a class. Success: 201. Errors: 401, 404 class not found, 409 class full or caller already has an active booking for it, 422 class already started.
- `DELETE /bookings/{id}` — Cancel the caller's booking. Success: 200. Errors: 401, 403 booking belongs to another user, 404 booking not found, 409 booking already cancelled.
- `GET /bookings/me` — List the caller's bookings. Success: 200. Errors: 401.

## Rules
1. A class cannot be overbooked: confirmed bookings must never exceed its `capacity`.
2. A user may have only one active (`confirmed`) booking per class; a second attempt returns 409.
3. Cancelling a booking sets its status to `cancelled` and frees one place, so another user can then book that class.
4. A class whose `startsAt` is in the past cannot be booked (422).

## Authentication
All endpoints require a bearer token using EmberForge's standard test tokens; missing or wrong tokens get 401. Classes and bookings belong to the user who created them: only the booking owner can cancel it (others get 403), and `GET /bookings/me` returns only the caller's bookings.
