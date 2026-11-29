<!-- Written by Muse Ember for the EmberForge scale run; not a customer document. -->

# Museum Exhibit Catalogue API
Curators use it to create and manage museum exhibits in a catalogue. Use in-memory storage, initially empty.

## Data
Exhibit record:
- `id`: string, server-set UUID
- `title`: string, required, 1-120 characters
- `accession_number`: string, required, 1-20 characters, unique
- `description`: string, optional, 0-1000 characters, default `""`
- `gallery`: string, required, one of `Ancient`, `Modern`, `Natural History`, `Art`
- `status`: string, one of `Draft`, `Published`, `Archived`, default `Draft`
- `acquisition_year`: integer or null, optional, 1800-2026
- `owner_id`: string, server-set from token
- `created_at`, `updated_at`: timestamps, server-set, `updated_at` changes on update

## Endpoints
- `POST /exhibits` — creates an exhibit. Success: 201. Errors: 401 missing/invalid token, 409 duplicate `accession_number`, 422 invalid/missing fields.
- `GET /exhibits` — lists the caller's exhibits, optionally filtered by `status` or `gallery`. Success: 200. Errors: 401, 422 invalid filter value.
- `GET /exhibits/{id}` — returns one exhibit. Success: 200. Errors: 401, 403 not owner, 404 not found.
- `PATCH /exhibits/{id}` — updates `title`, `description`, `gallery`, `acquisition_year`. Success: 200. Errors: 401, 403 not owner, 404, 409 duplicate `accession_number` if changed, 422 invalid fields.
- `POST /exhibits/{id}/publish` — changes status from `Draft` to `Published`. Success: 200. Errors: 401, 403 not owner, 404, 409 if not `Draft`.
- `DELETE /exhibits/{id}` — deletes an exhibit. Success: 204. Errors: 401, 403 not owner, 404.

## Rules
- `accession_number` must be globally unique; duplicates return 409.
- Only the owner can view, update, publish, or delete an exhibit.
- Status can only move `Draft` → `Published`; `Published` exhibits cannot be edited except via publish/delete rules, and cannot return to `Draft`.
- A user may own at most 100 exhibits; creating the 101st returns 409.

## Authentication
All endpoints require a bearer token using EmberForge's standard test tokens. Missing or wrong tokens return 401. Records belong to the user who created them; `owner_id` is set by the server and cannot be changed by clients.
