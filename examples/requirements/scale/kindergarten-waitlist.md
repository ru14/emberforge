<!-- Written by Muse Ember for the EmberForge scale run; not a customer document. -->

# Kindergarten Waitlist API
For kindergarten staff and parents to manage children waiting for a place. Use in-memory storage, initially empty.

## Data
Each waitlist entry has:
- `id`: UUID, set by server
- `child_name`: string, 1-50 characters, required
- `date_of_birth`: date, required
- `parent_name`: string, 1-50 characters, required
- `parent_email`: string, 5-100 characters, required
- `preferred_start_date`: date, required
- `status`: one of `waitlisted`, `offered`, `enrolled`, `withdrawn`; default `waitlisted`
- `owner_id`: set by server from the authenticated user
- `created_at`, `updated_at`: timestamps, set by server

## Endpoints
- `POST /waitlist-entries` — Create an entry. Success: 201. Errors: 401 if unauthenticated, 409 if duplicate or limit reached, 422 if fields invalid.
- `GET /waitlist-entries` — List the authenticated user's entries. Success: 200. Errors: 401 if unauthenticated.
- `GET /waitlist-entries/{id}` — Get one entry. Success: 200. Errors: 401 if unauthenticated, 403 if owned by another user, 404 if not found.
- `PATCH /waitlist-entries/{id}` — Update `preferred_start_date` or `status`. Success: 200. Errors: 401 if unauthenticated, 403 if owned by another user, 404 if not found, 409 if status change is not allowed, 422 if fields invalid.
- `DELETE /waitlist-entries/{id}` — Delete an entry. Success: 204. Errors: 401 if unauthenticated, 403 if owned by another user, 404 if not found.

## Rules
- A user may have at most 3 active (`waitlisted`, `offered`, or `enrolled`) entries; a 4th returns 409.
- The same `child_name` and `date_of_birth` combination cannot be duplicated for the same user; duplicates return 409.
- The child must be at least 3 years old on `preferred_start_date`; otherwise return 422.
- Status may only move forward: `waitlisted` → `offered` → `enrolled`, or any status → `withdrawn`; other changes return 409.

## Authentication
All endpoints require a bearer token using EmberForge's standard test tokens. Missing or wrong tokens return 401. Records belong to the user who created them; users can only list, view, update, or delete their own records.
