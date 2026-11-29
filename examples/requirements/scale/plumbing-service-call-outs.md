<!-- Written by Muse Ember for the EmberForge scale run; not a customer document. -->

# Plumbing Call-outs API
For plumbing dispatchers to create and track customer service call-outs from request to completion. Uses in-memory storage, initially empty.

## Data
Each call-out has:
- `id`: string, server-set, unique
- `customer_name`: string, required, 1-100 characters
- `phone`: string, required, 7-20 characters
- `address`: string, required, 1-200 characters
- `issue_description`: string, required, 1-500 characters
- `priority`: string, `low`, `medium`, or `high`; default `medium`
- `status`: string, `requested`, `scheduled`, `in_progress`, `completed`, or `cancelled`; default `requested`
- `scheduled_at`: timestamp or null, default null
- `created_by`: string, server-set from the authenticated user
- `created_at`, `updated_at`: timestamps, server-set

## Endpoints
- `POST /callouts` — Creates a call-out. Returns 201 with the record. Returns 401 for missing/invalid token, 422 for missing or invalid fields.
- `GET /callouts` — Lists the authenticated user's call-outs. Returns 200. Returns 401 for missing/invalid token.
- `GET /callouts/{id}` — Returns one call-out. Returns 200. Returns 401 for missing/invalid token, 404 if not found or not owned by the user.
- `PATCH /callouts/{id}` — Updates `priority`, `status`, and/or `scheduled_at`. Returns 200 with the updated record. Returns 401, 404, 409 for an invalid status change, 422 for invalid fields.
- `POST /callouts/{id}/cancel` — Cancels a call-out. Returns 200 with the record. Returns 401, 404, 409 if already completed or cancelled.
- `DELETE /callouts/{id}` — Deletes a call-out. Returns 204 with no body. Returns 401, 404, 409 if completed or cancelled.

## Rules
- Users can only view, update, cancel, or delete their own call-outs; another user's call-out returns 404.
- Status must move forward: `requested` → `scheduled` → `in_progress` → `completed`. Any non-completed call-out may be cancelled. Other transitions return 409.
- Completed or cancelled call-outs cannot be edited or deleted; attempts return 409.
- Setting status to `scheduled` requires a future `scheduled_at`; otherwise return 422.

## Authentication
All endpoints require a bearer token using EmberForge's standard test tokens. Missing or wrong tokens return 401. Records belong to the user who created them, recorded in `created_by`.
