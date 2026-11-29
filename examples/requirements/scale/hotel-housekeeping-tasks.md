<!-- Written by Muse Ember for the EmberForge scale run; not a customer document. -->

# Hotel Housekeeping Tasks API
For hotel housekeeping staff to create and track room cleaning tasks. Uses in-memory storage, initially empty.

## Data
Each task has:
- `id`: string, server-set UUID
- `room_number`: string, required, 1-10 characters
- `task_type`: string, required, one of `CLEANING`, `TURNOVER`, `INSPECTION`, `RESTOCK`
- `status`: string, one of `PENDING`, `IN_PROGRESS`, `DONE`, `CANCELLED`, default `PENDING`
- `priority`: string, one of `LOW`, `NORMAL`, `HIGH`, default `NORMAL`
- `assigned_to`: string or null, max 50 characters, default null
- `notes`: string, max 500 characters, default `""`
- `created_by`: string, server-set from the authenticated user
- `created_at`, `updated_at`: ISO 8601 timestamps, server-set

## Endpoints
- `POST /tasks` — Creates a task. Returns 201 with the task. Errors: 401 if unauthenticated, 422 if fields are missing or invalid.
- `GET /tasks` — Lists the authenticated user's tasks, optionally filtered by `?status=`. Returns 200. Errors: 401 if unauthenticated.
- `GET /tasks/{id}` — Returns one task. Returns 200. Errors: 401 if unauthenticated, 404 if not found or owned by another user.
- `PATCH /tasks/{id}` — Updates `status`, `priority`, `assigned_to`, or `notes`. Returns 200 with the updated task. Errors: 401 if unauthenticated, 403 if owned by another user, 404 if not found, 409 if the status change is not allowed, 422 if fields are invalid.
- `DELETE /tasks/{id}` — Deletes a task. Returns 204 with no body. Errors: 401 if unauthenticated, 403 if owned by another user, 404 if not found, 409 if status is `DONE`.

## Rules
- Status may only move `PENDING` → `IN_PROGRESS` → `DONE`, or `PENDING`/`IN_PROGRESS` → `CANCELLED`. `DONE` and `CANCELLED` are terminal; any further change returns 409.
- A user cannot have two active (`PENDING` or `IN_PROGRESS`) tasks with the same `room_number` and `task_type`; duplicates return 409.
- A user may have at most 100 tasks; creating the 101st returns 409.
- `updated_at` changes on every successful update; `id`, `created_by`, and `created_at` never change.

## Authentication
All endpoints require a bearer token using EmberForge's standard test tokens. Missing or wrong tokens return 401. Records belong to the user who created them: users can only list, view, and modify their own tasks.
