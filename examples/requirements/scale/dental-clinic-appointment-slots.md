<!-- Written by Muse Ember for the EmberForge scale run; not a customer document. -->

# Dental Clinic Appointment Slots API
For dental clinic staff to create appointment slots and for authenticated users to book and cancel them. Use in-memory storage, initially empty.

## Data
Each slot has: `id` (string, server-set UUID), `dentist_name` (string, 1-80 characters, required), `start_time` (ISO 8601 UTC datetime, required), `end_time` (ISO 8601 UTC datetime, required, after `start_time`, duration 15-120 minutes), `status` (`available`, `booked`, or `cancelled`, default `available`), `booked_by` (string or null, server-set on booking), `created_by` (string, server-set from token), `created_at` and `updated_at` (ISO 8601 datetimes, server-set).

## Endpoints
- `POST /slots` — Creates a slot. Returns 201 with the slot. Returns 401 for missing/invalid token, 422 for missing/invalid fields or `end_time` not after `start_time`, 409 for an overlapping slot for the same dentist.
- `GET /slots` — Lists slots, optionally filtered by `?status=available|booked|cancelled`. Returns 200. Returns 401 for missing/invalid token, 422 for an invalid `status` value.
- `GET /slots/{id}` — Returns one slot. Returns 200, 401 for missing/invalid token, 404 if not found.
- `POST /slots/{id}/book` — Books an available slot for the caller. Returns 200 with the updated slot. Returns 401, 404 if not found, 409 if not `available`.
- `POST /slots/{id}/cancel` — Cancels a slot. Returns 200 with the updated slot. Returns 401, 403 if caller is not the creator, 404 if not found, 409 if already `cancelled`.
- `DELETE /slots/{id}` — Deletes a slot. Returns 204 with no body. Returns 401, 403 if caller is not the creator, 404 if not found, 409 if the slot is `booked`.

## Rules
1. Slots for the same `dentist_name` (case-insensitive) must not overlap in time.
2. Only an `available` slot can be booked; booking sets `status` to `booked` and `booked_by` to the caller.
3. Only the creator can cancel or delete a slot; cancelling sets `status` to `cancelled`, and a `booked` slot cannot be deleted.
4. `updated_at` changes on every booking, cancellation, or other update.

## Authentication
All endpoints require a bearer token using EmberForge's standard test tokens (`emberforge-test-user-a` and `emberforge-test-user-b` for different users). Missing or wrong tokens return 401. Records belong to the user who created them, recorded in `created_by`.
