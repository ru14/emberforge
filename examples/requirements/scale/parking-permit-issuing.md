<!-- Written by Muse Ember for the EmberForge scale run; not a customer document. -->

# Parking Permit API
For parking office staff to issue and manage parking permits for residents. Uses in-memory storage, initially empty.

## Data
Permit record:
- `id`: string, server-set UUID
- `owner_id`: string, server-set from token
- `vehicle_plate`: string, 2-10 characters, uppercase letters, digits, and hyphens only
- `zone`: string, one of `A`, `B`, `C`
- `start_date`: date, ISO format `YYYY-MM-DD`
- `end_date`: date, ISO format `YYYY-MM-DD`
- `status`: string, server-set, `active` by default, or `cancelled`
- `created_at`: timestamp, server-set

## Endpoints
- `POST /permits` — Create a permit. Success: 201. Errors: 401 missing/invalid token, 409 duplicate or limit, 422 invalid fields.
- `GET /permits` — List permits belonging to the current user. Success: 200. Errors: 401 missing/invalid token.
- `GET /permits/{id}` — Get one permit by id. Success: 200. Errors: 401 missing/invalid token, 403 not owner, 404 not found.
- `PATCH /permits/{id}` — Update `zone` and/or `end_date` of a permit. Success: 200. Errors: 401 missing/invalid token, 403 not owner, 404 not found, 409 cancelled permit, 422 invalid fields.
- `POST /permits/{id}/cancel` — Cancel a permit. Success: 200. Errors: 401 missing/invalid token, 403 not owner, 404 not found, 409 already cancelled.

## Rules
- A user may have at most 3 `active` permits; creating a fourth returns 409.
- Only one `active` permit per `vehicle_plate` and `zone` with overlapping dates; duplicates return 409.
- `end_date` must be after `start_date` and no more than 365 days after it; otherwise 422.
- Cancelled permits cannot be updated or cancelled again; attempts return 409 and status remains `cancelled`.

## Authentication
All endpoints require a Bearer token using EmberForge's standard test tokens; missing or wrong tokens get 401. Records belong to the user who created them: `owner_id` is set from the token, clients cannot supply it, and users can only list, view, update, and cancel their own permits.
