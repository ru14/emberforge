<!-- Written by Muse Ember for the EmberForge scale run; not a customer document. -->

# Fleet Vehicle Maintenance Log API
For small fleet managers to record and review vehicle maintenance. Uses in-memory storage, initially empty.

## Data
Each maintenance record has:
- `id`: string, server-set UUID
- `vehicle_plate`: string, 2-10 characters, required, uppercase letters, digits, and hyphens
- `vehicle_model`: string, 1-50 characters, required
- `service_type`: string, required, one of `oil_change`, `tire_rotation`, `brake_inspection`, `engine_repair`, `other`
- `service_date`: date in `YYYY-MM-DD` format, required, not in the future
- `mileage_km`: integer, 0-1,000,000, required
- `cost_cents`: integer, 0-10,000,000, required
- `notes`: string, max 500 characters, optional, default `""`
- `created_by`: string, server-set from the authenticated user
- `created_at`: timestamp, server-set ISO 8601 UTC

## Endpoints
- `POST /maintenance-records` — Creates a record. Returns 201 with the record. Errors: 401 missing/invalid token, 409 duplicate record, 422 missing/invalid/out-of-range fields.
- `GET /maintenance-records` — Lists the caller's records, optionally filtered by exact `vehicle_plate` or `service_type` query parameters. Returns 200. Errors: 401 missing/invalid token.
- `GET /maintenance-records/{id}` — Returns one record. Returns 200. Errors: 401 missing/invalid token, 403 record belongs to another user, 404 record does not exist.
- `PATCH /maintenance-records/{id}` — Updates `service_type`, `service_date`, `cost_cents`, and/or `notes`. Returns 200 with the updated record. Errors: 401 missing/invalid token, 403 record belongs to another user, 404 record does not exist, 422 invalid values.
- `DELETE /maintenance-records/{id}` — Permanently deletes a record. Returns 204 with no body. Errors: 401 missing/invalid token, 403 record belongs to another user, 404 record does not exist.

## Rules
- Users can only view, update, and delete their own records; other users' records return 403.
- `service_date` must not be in the future.
- A duplicate record with the same `vehicle_plate`, `service_date`, `service_type`, and `mileage_km` for the same user returns 409 and is not created.
- After deletion, `GET` for that `id` returns 404.

## Authentication
All endpoints require `Authorization: Bearer <token>` using EmberForge's standard test tokens. Missing or wrong tokens return 401. Records belong to the user who created them; `created_by` is set by the server from the token and cannot be supplied by the client.
