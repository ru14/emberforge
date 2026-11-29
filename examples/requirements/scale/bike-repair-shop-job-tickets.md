<!-- Written by Muse Ember for the EmberForge scale run; not a customer document. -->

# Bike Repair Job Ticket API
For bike repair shop staff to create and track repair job tickets from intake to pickup. Uses in-memory storage, initially empty.

## Data
JobTicket fields:
- `id`: string, server-set UUID
- `customerName`: string, required, 1-80 characters
- `bikeModel`: string, required, 1-80 characters
- `issue`: string, required, 1-500 characters
- `status`: string, allowed `received`, `in_progress`, `ready`, `picked_up`; default `received`
- `priority`: string, allowed `low`, `normal`, `urgent`; default `normal`
- `estimatedCostCents`: integer, 0-1000000; default `0`
- `ownerId`: string, server-set from authenticated user
- `createdAt`, `updatedAt`: ISO 8601 timestamps, server-set; `updatedAt` changes on every update

## Endpoints
- `POST /job-tickets` — Create a ticket. Success: `201`. Errors: `401` missing/invalid token, `422` missing/invalid field.
- `GET /job-tickets` — List the caller's tickets, optionally filtered by `?status=`. Success: `200`. Errors: `401` missing/invalid token, `422` invalid `status` filter.
- `GET /job-tickets/{id}` — Get one ticket. Success: `200`. Errors: `401` missing/invalid token, `403` ticket belongs to another user, `404` ticket does not exist.
- `PATCH /job-tickets/{id}` — Update `status`, `priority`, or `estimatedCostCents`. Success: `200`. Errors: `401` missing/invalid token, `403` ticket belongs to another user, `404` ticket does not exist, `409` ticket is `picked_up`, `422` invalid field or invalid status transition.
- `DELETE /job-tickets/{id}` — Delete a ticket. Success: `204`. Errors: `401` missing/invalid token, `403` ticket belongs to another user, `404` ticket does not exist, `409` ticket is not `received`.

## Rules
- Status may only move forward: `received` → `in_progress` → `ready` → `picked_up`. Skipping or going backward returns `422`.
- A `picked_up` ticket cannot be edited or deleted; attempts return `409`.
- Only `received` tickets can be deleted; deleting others returns `409`.
- A user may have at most 50 tickets; creating a 51st returns `409`.

## Authentication
All endpoints require a Bearer token using EmberForge's standard test tokens. Missing or wrong tokens return `401`. Records belong to the user who created them; users can only list, view, update, and delete their own tickets.
