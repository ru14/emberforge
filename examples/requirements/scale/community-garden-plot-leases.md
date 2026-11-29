<!-- Written by Muse Ember for the EmberForge scale run; not a customer document. -->

# Community Garden Plot Lease API
Community garden coordinators and gardeners use this API to create and manage plot leases. Use in-memory storage, initially empty.

## Data
Each lease record has:
- `id`: string, server-set unique ID
- `plotCode`: string, 1-20 characters, uppercase letters, numbers, and hyphens
- `gardenerName`: string, 1-100 characters
- `startDate`: date in `YYYY-MM-DD` format
- `endDate`: date in `YYYY-MM-DD` format
- `status`: string, one of `active`, `expired`, `cancelled`; default `active`
- `ownerId`: string, server-set from the authenticated user
- `createdAt`: ISO 8601 timestamp, server-set

## Endpoints
- `POST /leases` — Creates a lease. Success: 201. Errors: 401 for missing or invalid token, 409 if an active lease already exists for the `plotCode`, 422 for missing or invalid fields.
- `GET /leases` — Lists leases belonging to the authenticated user. Success: 200. Errors: 401 for missing or invalid token.
- `GET /leases/{id}` — Returns one lease by ID. Success: 200. Errors: 401 for missing or invalid token, 403 if the lease belongs to another user, 404 if not found.
- `PATCH /leases/{id}` — Updates `endDate` and/or `status` for a lease. Success: 200. Errors: 401 for missing or invalid token, 403 if the lease belongs to another user, 404 if not found, 422 for invalid fields or invalid status change.
- `DELETE /leases/{id}` — Cancels a lease by setting its status to `cancelled`. Success: 204. Errors: 401 for missing or invalid token, 403 if the lease belongs to another user, 404 if not found.

## Rules
- `endDate` must be after `startDate`, and a lease may not exceed 366 days.
- Only one lease with status `active` may exist per `plotCode` at a time.
- A `cancelled` or `expired` lease cannot be changed back to `active`.
- Users can only view, update, or cancel their own leases.

## Authentication
All endpoints require a bearer token using EmberForge's standard test tokens. Missing or wrong tokens return 401. Records belong to the user who created them, as shown by the server-set `ownerId`.
