<!-- Written by Muse Ember for the EmberForge scale run; not a customer document. -->

# Camping Site Reservations API
Campground staff and campers use it to book, view, change, and cancel campsite stays. Use in-memory storage, initially empty.

## Data
Reservation: `id` (server-set UUID string), `owner_id` (server-set from token), `camper_name` (string 1-80 chars, required), `site_number` (integer 1-200, required), `start_date` (date YYYY-MM-DD, required), `end_date` (date YYYY-MM-DD, required), `party_size` (integer 1-12, default 2), `status` (`active`|`cancelled`, default `active`), `created_at`, `updated_at` (server-set ISO timestamps).

## Endpoints
- `POST /reservations` — Create a reservation. 201 with record. 401 unauthenticated, 409 overlapping active booking for same site, 422 invalid/missing fields.
- `GET /reservations` — List caller's reservations, optional `?status=active|cancelled`. 200 with list. 401 unauthenticated.
- `GET /reservations/{id}` — Get one reservation. 200 with record. 401 unauthenticated, 403 not owner, 404 not found.
- `PATCH /reservations/{id}` — Update `camper_name`, `start_date`, `end_date`, `party_size`. 200 with record. 401, 403, 404, 409 overlap, 422 invalid or cancelled.
- `DELETE /reservations/{id}` — Cancel reservation (`status=cancelled`). 200 with record. 401, 403, 404, 422 already cancelled.

## Rules
- `end_date` must be after `start_date`, stay is max 14 nights, and `start_date` must not be in the past; violations return 422.
- No overlapping active reservations for the same `site_number`; overlapping dates return 409.
- Only the owner can view, update, or cancel a reservation; others return 403.
- Cancelled reservations cannot be updated or cancelled again.

## Authentication
All endpoints require `Authorization: Bearer <EmberForge standard test token>`. Missing or wrong tokens get 401. Records belong to the user who created them; `owner_id` is set from the token, never from the request body.
