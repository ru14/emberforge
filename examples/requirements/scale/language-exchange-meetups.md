<!-- Written by Muse Ember for the EmberForge scale run; not a customer document. -->

# Language Exchange Meetups API
Language learners use it to create and join local meetups to practice a language in person. Use in-memory storage, initially empty.

## Data
**Meetup:** `id` (server-set UUID), `owner_id` (server-set from token), `title` (string, 3-80 chars, required), `language` (string, required, one of: English, Spanish, French, German, Italian, Portuguese, Japanese, Mandarin, Korean, Arabic), `location` (string, 3-100 chars, required), `starts_at` (ISO 8601 datetime, required, must be in future), `duration_minutes` (integer, 30-240, default 60), `capacity` (integer, 2-20, default 10), `description` (string, 0-500 chars, default ""), `created_at` and `updated_at` (server-set ISO 8601).

**RSVP:** `id` (server-set UUID), `meetup_id` (server-set), `user_id` (server-set from token), `created_at` (server-set ISO 8601).

## Endpoints
- `POST /meetups` — Create a meetup. 201 on success; 401 if unauthenticated; 422 if fields missing, invalid, or `starts_at` is in the past.
- `GET /meetups` — List all meetups, optionally filtered by `?language=Spanish`. 200 on success; 401 if unauthenticated; 422 if `language` filter is not an allowed value.
- `GET /meetups/{id}` — Get one meetup. 200 on success; 401 if unauthenticated; 404 if not found.
- `PATCH /meetups/{id}` — Update title, location, description, duration, capacity, or starts_at. 200 on success; 401 if unauthenticated; 403 if not owner; 404 if not found; 422 if fields invalid.
- `DELETE /meetups/{id}` — Delete a meetup and its RSVPs. 204 on success; 401 if unauthenticated; 403 if not owner; 404 if not found.
- `POST /meetups/{id}/rsvps` — RSVP to a meetup. 201 on success; 401 if unauthenticated; 404 if meetup not found; 409 if user already RSVP'd, is the owner, or meetup is full; 422 if meetup has already started.
- `GET /meetups/{id}/rsvps` — List RSVPs for a meetup. 200 on success; 401 if unauthenticated; 403 if not owner; 404 if meetup not found.

## Rules
1. A meetup's RSVPs cannot exceed its `capacity`; further RSVPs return 409.
2. Each user may RSVP to a given meetup only once; duplicates return 409.
3. Only the meetup's owner may update, delete, or list RSVPs for it; other users get 403.
4. A meetup cannot be created or rescheduled to a time in the past; such requests return 422.

## Authentication
All endpoints require a bearer token using EmberForge's standard test tokens (`Authorization: Bearer <token>`). Missing or wrong tokens return 401. Records belong to the user who created them: `owner_id` and RSVP `user_id` are set from the token and cannot be supplied by the client.
