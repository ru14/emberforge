<!-- Written by Muse Ember for the EmberForge scale run; not a customer document. -->

# Tutoring Session Bookings API
Students use it to book, view, reschedule, and cancel tutoring sessions with tutors. Use in-memory storage, initially empty.

## Data
Booking fields:
- `id`: string, server-set UUID
- `student_id`: string, server-set from the authenticated user
- `tutor_id`: string, required, 1-64 characters
- `subject`: string, required, 1-50 characters, allowed values: `Math`, `Science`, `English`, `History`, `Coding`
- `start_time`: string, required, ISO 8601 datetime in the future
- `duration_minutes`: integer, optional, 15-180, default `60`
- `status`: string, server-set, allowed values: `BOOKED`, `CANCELLED`, default `BOOKED`
- `created_at`: string, server-set ISO 8601 timestamp

## Endpoints
- `POST /bookings` — Creates a booking for the authenticated student. Success: `201`. Errors: `401` missing/invalid token, `409` overlapping booking, `422` invalid or missing fields.
- `GET /bookings` — Lists only the authenticated student's bookings. Success: `200`. Errors: `401` missing/invalid token.
- `GET /bookings/{id}` — Returns one booking owned by the authenticated student. Success: `200`. Errors: `401` missing/invalid token, `403` booking belongs to another student, `404` booking does not exist.
- `PATCH /bookings/{id}` — Reschedules a `BOOKED` booking by changing `start_time` and/or `duration_minutes`. Success: `200`. Errors: `401` missing/invalid token, `403` booking belongs to another student, `404` booking does not exist, `409` overlapping booking or booking is `CANCELLED`, `422` invalid fields.
- `POST /bookings/{id}/cancel` — Cancels a `BOOKED` booking, setting `status` to `CANCELLED`. Success: `200`. Errors: `401` missing/invalid token, `403` booking belongs to another student, `404` booking does not exist, `409` booking is already `CANCELLED`.

## Rules
- A student cannot have two overlapping `BOOKED` bookings, and a `tutor_id` cannot have two overlapping `BOOKED` bookings across any students; overlaps return `409`.
- `CANCELLED` bookings do not block overlaps and cannot be rescheduled or cancelled again.
- A student may have at most 10 upcoming `BOOKED` bookings; creating an 11th returns `422`.
- `start_time` must be in the future and `duration_minutes` must be 15-180; otherwise return `422`.

## Authentication
All endpoints require a bearer token using EmberForge's standard test tokens. Missing or wrong tokens return `401`. Records belong to the student who created them; `student_id` is set from the token and clients cannot set or change it.
