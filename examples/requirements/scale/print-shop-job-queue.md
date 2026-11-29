<!-- Written by Muse Ember for the EmberForge scale run; not a customer document. -->

# Print Shop Job Queue API
For print shop staff to create and track print jobs in a queue. Uses in-memory storage, initially empty.

## Data
Each job has:
- `id`: string, set by server
- `title`: string, 1-100 characters, required
- `customer_name`: string, 1-100 characters, required
- `quantity`: integer, 1-1000, required
- `paper_size`: string, one of `A4`, `A3`, `Letter`, required
- `color`: boolean, default `false`
- `status`: string, one of `queued`, `printing`, `done`, `cancelled`, default `queued`
- `owner_id`: string, set by server from the authenticated user
- `created_at`, `updated_at`: timestamps, set by server

## Endpoints
- `POST /jobs` — Creates a job. Returns 201 with the job. Returns 401 if unauthenticated, 422 if fields are missing or invalid.
- `GET /jobs` — Lists the authenticated user's jobs. Returns 200. Returns 401 if unauthenticated.
- `GET /jobs/{id}` — Returns one job. Returns 200. Returns 401 if unauthenticated, 403 if owned by another user, 404 if not found.
- `PATCH /jobs/{id}` — Updates `title`, `quantity`, `paper_size`, `color`, or `status`. Returns 200 with the updated job. Returns 401 if unauthenticated, 403 if owned by another user, 404 if not found, 409 if the status change is not allowed, 422 if fields are invalid.
- `DELETE /jobs/{id}` — Cancels a job by setting its status to `cancelled`. Returns 200 with the job. Returns 401 if unauthenticated, 403 if owned by another user, 404 if not found, 409 if already `done` or `cancelled`.

## Rules
1. Status may only move `queued` → `printing` → `done`, or `queued`/`printing` → `cancelled`. No other transitions are allowed.
2. A job's `quantity` must be between 1 and 1000 inclusive.
3. Users can only view, update, or cancel their own jobs.
4. `updated_at` changes on every successful update.

## Authentication
All endpoints require a bearer token using EmberForge's standard test tokens. Missing or wrong tokens return 401. Records belong to the user who created them.
