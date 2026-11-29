<!-- Written by Muse Ember for the EmberForge scale run; not a customer document. -->

# Volunteer Shift Sign-Ups API
Volunteer coordinators use it to publish shifts and collect sign-ups from volunteers. Use in-memory storage, initially empty.

## Data
**Shift:** `id` (server-set string), `title` (string, 1-80 chars, required), `starts_at` (ISO 8601 datetime, required), `ends_at` (ISO 8601 datetime, required), `capacity` (integer, 1-50, default 10), `location` (string, 1-100 chars, required), `created_by` (server-set from token), `created_at` (server-set ISO 8601 datetime).

**SignUp:** `id` (server-set string), `shift_id` (server-set from path), `volunteer_name` (string, 1-80 chars, required), `volunteer_email` (string, 3-120 chars, required, must contain `@`), `created_at` (server-set ISO 8601 datetime).

## Endpoints
- `POST /shifts` — Create a shift. Success: 201. Errors: 401 missing/invalid token, 422 invalid fields.
- `GET /shifts` — List all shifts. Success: 200. Errors: 401 missing/invalid token.
- `GET /shifts/{id}` — Get one shift. Success: 200. Errors: 401 missing/invalid token, 404 shift not found.
- `PATCH /shifts/{id}` — Update a shift's title, times, capacity, or location. Success: 200. Errors: 401 missing/invalid token, 403 not the owner, 404 shift not found, 422 invalid fields.
- `DELETE /shifts/{id}` — Delete a shift and its sign-ups. Success: 204. Errors: 401 missing/invalid token, 403 not the owner, 404 shift not found.
- `POST /shifts/{id}/signups` — Sign a volunteer up for a shift. Success: 201. Errors: 401 missing/invalid token, 404 shift not found, 409 shift full or duplicate email, 422 invalid fields.
- `GET /shifts/{id}/signups` — List sign-ups for a shift. Success: 200. Errors: 401 missing/invalid token, 404 shift not found.

## Rules
- `ends_at` must be after `starts_at`, otherwise 422.
- A shift cannot have more sign-ups than its `capacity`; further sign-ups get 409.
- The same `volunteer_email` cannot sign up twice for the same shift; duplicates get 409.
- Only the user who created a shift can update or delete it; others get 403.

## Authentication
All endpoints require a bearer token using EmberForge's standard test tokens; missing or wrong tokens get 401. Shifts belong to the user who created them, recorded in `created_by`.
