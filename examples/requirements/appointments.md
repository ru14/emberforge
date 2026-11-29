# Appointment Booking API

A clinic books appointments into one shared calendar. Use in-memory storage, initially empty.

## Data
An appointment has: id (server-assigned positive integer), title (1 to 100 characters), start
and end (date-times in ISO 8601 with a timezone), and owner (the signed-in user, set by the
server).

## Rules
- end must be after start, and an appointment lasts at most 4 hours; otherwise 422.
- Two appointments may not overlap, whoever owns them. Touching is allowed: one may start
  exactly when another ends. An overlapping booking gets 409.

## Endpoints
- POST /appointments books one: 201; 409 on overlap; 422 for invalid or unexpected fields.
- GET /appointments lists all appointments that intersect the required query range from and
  to (date-times); 422 if from is not before to. Sorted by start.
- GET /appointments/{id}: 200 or 404.
- PATCH /appointments/{id} changes title, start or end: 200; 403 if not the owner; 404 if
  unknown; 409 if the new time overlaps another appointment (not itself); 422 if invalid.
- DELETE /appointments/{id}: 204; 403 if not the owner; 404 if unknown.

## Authentication
Every endpoint requires a bearer token (EmberForge's standard test tokens); otherwise 401.
