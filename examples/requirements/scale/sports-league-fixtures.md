<!-- Written by Muse Ember for the EmberForge scale run; not a customer document. -->

# Fixtures API
For league organisers to schedule and manage sports fixtures. Use in-memory storage, initially empty.

## Data
Each fixture has:
- `id`: string, server-set UUID
- `homeTeam`: string, 2–50 characters, required
- `awayTeam`: string, 2–50 characters, required
- `league`: string, 2–50 characters, required
- `venue`: string, 2–100 characters, required
- `scheduledAt`: ISO 8601 datetime string, required
- `status`: string, one of `scheduled`, `completed`, `cancelled`; default `scheduled`
- `createdBy`: string, server-set from the authenticated user
- `createdAt`, `updatedAt`: ISO 8601 datetime strings, server-set

## Endpoints
- `POST /fixtures` — Create a fixture. Returns `201` with the fixture. Errors: `401` missing/invalid token, `409` duplicate fixture, `422` invalid or missing fields.
- `GET /fixtures` — List fixtures for the authenticated user, optionally filtered by `league` and `status`. Returns `200`. Errors: `401` missing/invalid token.
- `GET /fixtures/{id}` — Get one fixture by id. Returns `200`. Errors: `401` missing/invalid token, `403` fixture belongs to another user, `404` not found.
- `PATCH /fixtures/{id}` — Update `venue`, `scheduledAt`, or `status`. Returns `200` with the updated fixture. Errors: `401` missing/invalid token, `403` fixture belongs to another user, `404` not found, `409` fixture is `completed` or `cancelled`, `422` invalid fields.
- `DELETE /fixtures/{id}` — Delete a fixture. Returns `204`. Errors: `401` missing/invalid token, `403` fixture belongs to another user, `404` not found, `409` fixture is `completed`.

## Rules
- `homeTeam` and `awayTeam` must differ, otherwise `422`.
- A fixture with the same `league`, `homeTeam`, `awayTeam`, and `scheduledAt` as an existing fixture returns `409`.
- Only the user who created a fixture can view, update, or delete it; other users get `403`.
- A `completed` fixture cannot be updated or deleted; attempts return `409`.

## Authentication
All endpoints require a bearer token using EmberForge's standard test tokens. Missing or wrong tokens return `401`. Records belong to the user who created them.
