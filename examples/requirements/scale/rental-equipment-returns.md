<!-- Written by Muse Ember for the EmberForge scale run; not a customer document. -->

# Rental Equipment Returns API
Rental shop staff use it to record equipment returns, check their condition, and track completion. Use in-memory storage, initially empty.

## Data
Each return has:
- `id`: string, server-set UUID
- `owner_id`: string, server-set from the authenticated user
- `rental_id`: string, 1-50 characters, required
- `equipment_name`: string, 1-100 characters, required
- `condition`: string, required, one of `good`, `damaged`, `missing`
- `days_late`: integer, 0-365, default `0`
- `notes`: string, 0-500 characters, optional, default empty
- `status`: string, server-set, `pending` on creation, can become `completed`
- `created_at`: timestamp, server-set

## Endpoints
- `POST /returns` — Create a return. Success: `201`. Errors: `401` missing/invalid token, `409` duplicate `rental_id` for this user, `422` invalid/missing fields.
- `GET /returns` — List the authenticated user's returns. Success: `200`. Errors: `401`.
- `GET /returns/{id}` — Get one return by id. Success: `200`. Errors: `401`, `403` not owner, `404` not found.
- `PATCH /returns/{id}` — Update `condition`, `days_late`, or `notes`. Success: `200`. Errors: `401`, `403`, `404`, `409` already completed, `422` invalid fields.
- `POST /returns/{id}/complete` — Mark a return `completed`. Success: `200`. Errors: `401`, `403`, `404`, `409` already completed.
- `DELETE /returns/{id}` — Delete a return. Success: `204`. Errors: `401`, `403`, `404`, `409` already completed.

## Rules
- `rental_id` must be unique per owner; a second create with the same `rental_id` returns `409`.
- Only the owner who created a return can view, update, complete, or delete it; other users get `403`.
- A `completed` return cannot be updated, completed again, or deleted; attempts return `409`.
- Listing returns only returns records owned by the authenticated user.

## Authentication
All endpoints require a bearer token using EmberForge's standard test tokens, sent as `Authorization: Bearer <token>`. Missing or wrong tokens get `401`. Records belong to the user who created them; `owner_id` is set from the token and cannot be supplied by the client.
