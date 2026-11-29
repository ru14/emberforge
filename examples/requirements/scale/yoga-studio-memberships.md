<!-- Written by Muse Ember for the EmberForge scale run; not a customer document. -->

# Yoga Studio Memberships API
Studio staff use this API to create and manage yoga memberships for members. Use in-memory storage, initially empty.

## Data
Membership fields:
- `id`: string, server-set UUID
- `owner_id`: string, server-set from the bearer token
- `member_name`: string, 1-80 characters, required
- `email`: string, 3-120 characters, must contain `@`, required
- `plan`: string, one of `drop-in`, `monthly`, `annual`, required
- `sessions_per_month`: integer, 1-30, default `4`
- `price_cents`: integer, 0-100000, default `0`
- `status`: string, one of `active`, `paused`, `cancelled`, default `active`
- `start_date`: string, `YYYY-MM-DD`, required
- `end_date`: string, `YYYY-MM-DD`, optional, must be after `start_date` if given
- `created_at`, `updated_at`: ISO 8601 timestamps, server-set

## Endpoints
- `POST /memberships` — Create a membership. Success: `201`. Errors: `401` missing/invalid token, `409` duplicate active/paused membership for same email, `422` invalid/missing fields.
- `GET /memberships` — List the caller's memberships, optionally filtered by `?status=`. Success: `200`. Errors: `401`.
- `GET /memberships/{id}` — Get one membership. Success: `200`. Errors: `401`, `403` owned by another user, `404` not found.
- `PATCH /memberships/{id}` — Update `plan`, `sessions_per_month`, `price_cents`, `status`, or `end_date`. Success: `200`. Errors: `401`, `403`, `404`, `409` if cancelled, `422` invalid fields.
- `DELETE /memberships/{id}` — Cancel a membership by setting `status` to `cancelled`. Success: `200`. Errors: `401`, `403`, `404`, `409` if already cancelled.

## Rules
1. A user may have only one `active` or `paused` membership per `email`; a second one returns `409`.
2. `sessions_per_month` limits by plan: `drop-in` max `4`, `monthly` max `12`, `annual` max `30`; exceeding returns `422`.
3. Cancelled memberships cannot be edited or cancelled again; attempts return `409`.
4. Users can only access their own memberships; accessing another user's returns `403`, and lists never include others' records.

## Authentication
All endpoints require `Authorization: Bearer <token>` using EmberForge's standard test tokens. Missing or wrong tokens return `401`. Records belong to the user who created them, stored as `owner_id`.
