<!-- Written by Muse Ember for the EmberForge scale run; not a customer document. -->

# Pallet Locations API
Warehouse staff use it to register pallet storage locations and track whether each location is empty, reserved, or occupied. Use in-memory storage, initially empty.

## Data
Each pallet location has:
- `id`: string, server-set on creation
- `code`: string, 3-20 characters, uppercase letters, numbers, and hyphens only, unique
- `zone`: string, one of `A`, `B`, `C`, `D`
- `aisle`: integer, 1-99
- `bay`: integer, 1-50
- `level`: integer, 1-4
- `capacity`: integer, 1-10, default `1`
- `status`: string, one of `EMPTY`, `RESERVED`, `OCCUPIED`, default `EMPTY`
- `pallet_id`: string, 1-20 characters, or null; required when status is `OCCUPIED`
- `created_by`: string, server-set from the authenticated user
- `created_at`, `updated_at`: ISO 8601 timestamps, server-set

## Endpoints
- `POST /pallet-locations` — Creates a location. Returns 201 with the record. Returns 401 if unauthenticated, 409 if `code` already exists, 422 if fields are missing or invalid.
- `GET /pallet-locations` — Lists locations, optionally filtered by `status` or `zone` query parameters. Returns 200, or 401 if unauthenticated.
- `GET /pallet-locations/{id}` — Returns one location. Returns 200, 401 if unauthenticated, or 404 if not found.
- `PATCH /pallet-locations/{id}` — Updates `status`, `capacity`, or `pallet_id`. Returns 200 with the updated record. Returns 401 if unauthenticated, 403 if not the owner, 404 if not found, 409 if the status change is not allowed, or 422 if fields are invalid.
- `POST /pallet-locations/{id}/assign-pallet` — Assigns a pallet by setting `pallet_id` and status to `OCCUPIED`. Returns 200 with the updated record. Returns 401 if unauthenticated, 403 if not the owner, 404 if not found, 409 if the location is not `EMPTY`, or 422 if `pallet_id` is missing or invalid.
- `DELETE /pallet-locations/{id}` — Deletes a location. Returns 204 with no body. Returns 401 if unauthenticated, 403 if not the owner, 404 if not found, or 409 if the location is `OCCUPIED`.

## Rules
- `code` must be unique across all locations, compared case-insensitively.
- A location can only be assigned a pallet when its status is `EMPTY`; assigning sets it to `OCCUPIED`.
- An `OCCUPIED` location cannot be deleted; it must first be changed to `EMPTY` with `pallet_id` set to null.
- Only the user who created a location can update, assign a pallet to, or delete it.

## Authentication
All endpoints require an `Authorization: Bearer <token>` header using EmberForge's standard test tokens. Missing or invalid tokens return 401. Records belong to the user who created them, stored in `created_by`; any authenticated user can list and view locations, but only the owner can modify or delete them, with others receiving 403.
