<!-- Written by Muse Ember for the EmberForge scale run; not a customer document. -->

# Employee Leave Requests API
Employees submit and track leave requests, and managers approve or deny them. Use in-memory storage, initially empty.

## Data
- `id`: string, server-set UUID.
- `employee_id`: string, server-set from token (owner).
- `leave_type`: string, required, one of `vacation`, `sick`, `personal`.
- `start_date`: string date `YYYY-MM-DD`, required.
- `end_date`: string date `YYYY-MM-DD`, required.
- `reason`: string, optional, max 500 chars, default `""`.
- `status`: string, server-set, one of `pending`, `approved`, `denied`, `cancelled`, default `pending`.
- `created_at`, `updated_at`: ISO 8601 timestamps, server-set.

## Endpoints
- `POST /leave-requests` — create request. 201 on success; 401 unauthenticated; 422 invalid/missing fields.
- `GET /leave-requests` — list own requests, optional `?status=`. 200; 401.
- `GET /leave-requests/{id}` — get one request. 200; 401; 403 if not owner or manager; 404 if not found.
- `PATCH /leave-requests/{id}` — update `leave_type`, dates, `reason` on own pending request. 200; 401; 403; 404; 409 if not pending; 422 invalid.
- `POST /leave-requests/{id}/approve` — manager approves pending request. 200; 401; 403 if not manager; 404; 409 if not pending.
- `POST /leave-requests/{id}/deny` — manager denies pending request. 200; 401; 403 if not manager; 404; 409 if not pending.
- `POST /leave-requests/{id}/cancel` — owner cancels own pending request. 200; 401; 403; 404; 409 if not pending.

## Rules
- `end_date` must be on/after `start_date` and span at most 30 days, else 422.
- A new/updated request overlapping an existing `pending` or `approved` request for same employee returns 409.
- Only `pending` requests can be edited, approved, denied, or cancelled; status changes update `updated_at`.
- Employees see only their own requests in list; managers can view any by id.

## Authentication
All endpoints require `Authorization: Bearer <token>` using EmberForge's standard test tokens (employee and manager tokens). Missing or wrong tokens get 401. Records belong to the user who created them (`employee_id`).
