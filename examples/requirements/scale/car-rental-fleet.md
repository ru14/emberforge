<!-- Written by Muse Ember for the EmberForge scale run; not a customer document. -->

# Car Rental Fleet API
Fleet managers use it to register rental cars and track their availability for rent. Use in-memory storage, initially empty.

## Data
Car: `id` (server-set UUID string), `ownerId` (server-set from token), `licensePlate` (string, 2-10 chars, required), `make` (string, 1-30 chars, required), `model` (string, 1-30 chars, required), `year` (integer, 1990-2026, required), `dailyRateCents` (integer, 100-100000, required), `status` (enum: `available`, `rented`, `maintenance`; default `available`), `createdAt`, `updatedAt` (server-set ISO 8601 timestamps).

## Endpoints
- `POST /cars` — Create a car. 201 on success; 401 missing/invalid token; 409 duplicate `licensePlate` for owner; 422 invalid or missing fields.
- `GET /cars` — List owner's cars, optional `?status=` filter. 200; 401.
- `GET /cars/{id}` — Get one car. 200; 401; 403 if not owner; 404 if not found.
- `PATCH /cars/{id}` — Update `make`, `model`, `year`, `dailyRateCents`, `status`. 200; 401; 403; 404; 422 invalid values.
- `DELETE /cars/{id}` — Delete a car. 204; 401; 403; 404; 409 if rented.
- `POST /cars/{id}/rent` — Mark car as rented. 200; 401; 403; 404; 409 if not available.
- `POST /cars/{id}/return` — Mark car as available. 200; 401; 403; 404; 409 if not rented.

## Rules
- `licensePlate` is unique per owner, case-insensitive; the same plate is allowed for different owners.
- Only `available` cars can be rented; only `rented` cars can be returned.
- Rented cars cannot be deleted or set to `maintenance`.
- `PATCH` may only change status between `available` and `maintenance`; rent/return handle `rented`.

## Authentication
All endpoints require a Bearer token using EmberForge's standard test tokens; missing or wrong tokens get 401. Cars belong to the user who created them; `ownerId` is set by the server and cannot be supplied or changed by the client.
