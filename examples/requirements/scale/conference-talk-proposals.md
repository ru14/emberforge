<!-- Written by Muse Ember for the EmberForge scale run; not a customer document. -->

# Conference Talk Proposals API
Speakers use it to create and submit talk proposals for a conference, and manage their own proposals before submission. Use in-memory storage, initially empty.

## Data
- `id`: string, server-set UUID.
- `owner_id`: string, server-set from the token.
- `title`: string, required, 5-120 characters.
- `abstract`: string, required, 20-1000 characters.
- `track`: string, required, one of `Frontend`, `Backend`, `DevOps`, `AI`, `Career`.
- `duration_minutes`: integer, optional, one of 15, 30, 45, 60, default 30.
- `status`: string, server-set, one of `draft`, `submitted`, default `draft`.
- `created_at`, `updated_at`: ISO 8601 timestamps, server-set; `updated_at` changes on update.

## Endpoints
- `POST /proposals` — create a proposal. 201 with the record. 401 unauthenticated, 422 invalid or missing fields, 409 duplicate title.
- `GET /proposals` — list the caller's proposals only. 200 with an array. 401 unauthenticated.
- `GET /proposals/{id}` — get one proposal. 200 with the record. 401 unauthenticated, 403 if owned by another user, 404 if not found.
- `PATCH /proposals/{id}` — update `title`, `abstract`, `track`, or `duration_minutes` of a draft. 200 with the record. 401, 403, 404, 409 if not a draft, 422 invalid fields.
- `POST /proposals/{id}/submit` — change a draft to `submitted`. 200 with the record. 401, 403, 404, 409 if already submitted or limit reached.
- `DELETE /proposals/{id}` — delete a draft. 204 with no body. 401, 403, 404, 409 if submitted.

## Rules
1. `title` must be unique per owner, case-insensitive; duplicates return 409 on create or update.
2. Submitted proposals cannot be edited or deleted.
3. A user may have at most 3 submitted proposals; further submits return 409.
4. Listing and getting never expose another user's proposals.

## Authentication
All endpoints require `Authorization: Bearer <token>` using EmberForge's standard test tokens. Missing or wrong tokens return 401. Records belong to the user who created them, recorded as `owner_id`.
