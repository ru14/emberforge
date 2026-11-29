<!-- Written by Muse Ember for the EmberForge scale run; not a customer document. -->

# Student Club Membership API
For student club officers to manage who belongs to their clubs and each member's role and status. Uses in-memory storage, initially empty.

## Data
Each membership record has:
- `id`: string UUID, server-set
- `ownerId`: string, server-set from the authenticated user
- `studentName`: string, 1-100 characters, required
- `studentEmail`: string, 3-254 characters, required, must contain `@`
- `clubName`: string, 1-100 characters, required
- `role`: string, one of `member`, `officer`, `president`; default `member`
- `status`: string, one of `pending`, `active`, `inactive`; default `pending`
- `createdAt`, `updatedAt`: ISO 8601 timestamps, server-set

## Endpoints
- `POST /memberships` — Creates a membership. Success: 201. Errors: 401 unauthenticated, 409 duplicate email for same club, 422 invalid or missing fields.
- `GET /memberships` — Lists the authenticated user's memberships, optionally filtered by `clubName` and `status` query parameters. Success: 200. Errors: 401 unauthenticated, 422 invalid filter value.
- `GET /memberships/{id}` — Gets one membership by id. Success: 200. Errors: 401 unauthenticated, 404 not found or owned by another user.
- `PATCH /memberships/{id}` — Updates `role` and/or `status`. Success: 200. Errors: 401 unauthenticated, 404 not found or owned by another user, 422 invalid values or invalid status change.
- `DELETE /memberships/{id}` — Deletes a membership. Success: 204. Errors: 401 unauthenticated, 404 not found or owned by another user.

## Rules
- `studentEmail` is unique per `clubName` for the same owner, case-insensitive; duplicates return 409.
- Status may only change `pending` to `active` or `inactive`, and `active` to `inactive`, and `inactive` to `active`; other changes return 422.
- A user may have at most 500 memberships; creating more returns 409.

## Authentication
All endpoints require a bearer token using EmberForge's standard test tokens. Missing or wrong tokens return 401. Records belong to the user who created them (`ownerId`); users can only list, view, update, and delete their own records.
