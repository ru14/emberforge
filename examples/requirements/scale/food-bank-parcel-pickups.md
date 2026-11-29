<!-- Written by Muse Ember for the EmberForge scale run; not a customer document. -->

# Food Bank Parcel Pickups API
Volunteers and food bank staff use it to book, view, collect, and cancel food parcel pickups. Use in-memory storage, initially empty.

## Data
Each pickup record has:
- `id`: string, server-set UUID
- `household_name`: string, 1-100 characters, required
- `pickup_date`: string date `YYYY-MM-DD`, required, must be today or in the future
- `parcel_size`: string, one of `small`, `medium`, `large`, required
- `dietary_notes`: string, 0-200 characters, optional, default `""`
- `status`: string, one of `booked`, `collected`, `cancelled`, server-set, default `booked`
- `created_by`: string, server-set from the authenticated user
- `created_at`: string ISO 8601 timestamp, server-set

## Endpoints
- `POST /pickups` — Creates a pickup for the authenticated user. Success: `201`. Errors: `401` missing/invalid token, `422` missing/invalid fields or past date, `409` duplicate booking for same household and date.
- `GET /pickups` — Lists only the authenticated user's pickups. Success: `200`. Errors: `401` missing/invalid token.
- `GET /pickups/{id}` — Returns one pickup owned by the authenticated user. Success: `200`. Errors: `401` missing/invalid token, `403` owned by another user, `404` not found.
- `POST /pickups/{id}/collect` — Marks a `booked` pickup as `collected`. Success: `200`. Errors: `401` missing/invalid token, `403` owned by another user, `404` not found, `409` already `collected` or `cancelled`.
- `POST /pickups/{id}/cancel` — Marks a `booked` pickup as `cancelled`. Success: `200`. Errors: `401` missing/invalid token, `403` owned by another user, `404` not found, `409` already `collected` or `cancelled`.

## Rules
- A household may have only one `booked` pickup per `pickup_date`; a second attempt returns `409`.
- Only `booked` pickups can be collected or cancelled; `collected` and `cancelled` are final.
- Users can only see and change their own pickups.

## Authentication
All endpoints require a bearer token using EmberForge's standard test tokens. Missing or wrong tokens return `401`. Records belong to the user who created them, stored in `created_by`.
