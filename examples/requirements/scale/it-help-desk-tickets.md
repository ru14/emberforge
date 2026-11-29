<!-- Written by Muse Ember for the EmberForge scale run; not a customer document. -->

# IT Help Desk Tickets API
For employees to create and track IT help desk tickets. Use in-memory storage, initially empty.

## Data
Ticket: `id` (string, server-generated), `title` (string, 1-120 chars, required), `description` (string, 1-2000 chars, required), `priority` (enum: `low`, `medium`, `high`, `critical`; default `medium`), `status` (enum: `open`, `in_progress`, `resolved`, `closed`; default `open`), `owner_id` (string, server-set from token), `created_at` and `updated_at` (ISO 8601 timestamps, server-set).

## Endpoints
- `POST /tickets` — Create a ticket. Success: 201 with ticket. Errors: 401 unauthenticated, 422 missing/invalid fields.
- `GET /tickets` — List caller's tickets, optional `?status=` filter. Success: 200 with array. Errors: 401 unauthenticated.
- `GET /tickets/{id}` — Get one ticket. Success: 200 with ticket. Errors: 401 unauthenticated, 403 not owner, 404 not found.
- `PATCH /tickets/{id}` — Update `title`, `description`, `priority`, or `status`. Success: 200 with ticket. Errors: 401 unauthenticated, 403 not owner, 404 not found, 409 ticket closed, 422 invalid fields.
- `DELETE /tickets/{id}` — Delete a ticket. Success: 204 with no body. Errors: 401 unauthenticated, 403 not owner, 404 not found.

## Rules
- Status may only move forward: `open` → `in_progress` → `resolved` → `closed`. Skipping or going backwards returns 422.
- Closed tickets cannot be edited; `PATCH` returns 409.
- List returns only the caller's tickets, newest first, maximum 100.
- `priority` and `status` must be allowed values, otherwise 422.

## Authentication
All endpoints require a Bearer token using EmberForge's standard test tokens; missing or wrong tokens get 401. Records belong to the user who created them; other users get 403 and do not see them in lists.
