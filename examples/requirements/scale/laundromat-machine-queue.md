<!-- Written by Muse Ember for the EmberForge scale run; not a customer document. -->

# Laundromat Machine Queue API
Customers and staff use it to see washer/dryer availability and join a fair queue for a machine. Use in-memory storage, initially empty.

## Data
Machine: `id` (server-set UUID), `name` (string, 1-30 chars, unique), `type` (enum: `washer`, `dryer`), `status` (enum: `available`, `in_use`, `out_of_order`, default `available`), `created_by` (server-set from token), `created_at` (server-set timestamp).

QueueEntry: `id` (server-set UUID), `machine_id` (UUID), `owner_id` (server-set from token), `status` (enum: `waiting`, `in_progress`, `done`, `cancelled`, default `waiting`), `position` (integer, server-set, starting at 1), `created_at` (server-set timestamp), `started_at` (timestamp or null), `completed_at` (timestamp or null).

## Endpoints
- `POST /machines` — Create a machine. Success: 201. Errors: 401 missing/invalid token, 409 duplicate `name`, 422 invalid/missing fields.
- `GET /machines` — List all machines. Success: 200. Errors: 401 missing/invalid token.
- `GET /machines/{id}` — Get one machine. Success: 200. Errors: 401 missing/invalid token, 404 machine not found.
- `POST /machines/{id}/queue` — Join that machine's queue. Success: 201. Errors: 401 missing/invalid token, 404 machine not found, 409 user already has an active entry or queue is full, 422 machine is `out_of_order`.
- `GET /machines/{id}/queue` — List waiting/in-progress entries for a machine in position order. Success: 200. Errors: 401 missing/invalid token, 404 machine not found.
- `POST /queue-entries/{id}/start` — Start the entry if it is first waiting and machine is not `in_use`. Success: 200. Errors: 401 missing/invalid token, 403 entry belongs to another user, 404 entry not found, 409 entry is not first waiting or machine already `in_use`.
- `POST /queue-entries/{id}/cancel` — Cancel a waiting/in-progress entry. Success: 200. Errors: 401 missing/invalid token, 403 entry belongs to another user, 404 entry not found, 409 entry already `done`/`cancelled`.

## Rules
- A machine holds at most 5 `waiting` entries; further joins return 409.
- Only one entry per machine may be `in_progress` at a time; starting sets the machine to `in_use`, cancelling/completing it returns the machine to `available`.
- A user may have only one active (`waiting` or `in_progress`) entry per machine.
- Positions are assigned in creation order and remaining waiting positions are recalculated after a cancellation.

## Authentication
All endpoints require a bearer token using EmberForge's standard test tokens; missing or wrong tokens return 401. Queue entries belong to the user who created them, and only that owner may start or cancel them.
