<!-- Written by Muse Ember for the EmberForge scale run; not a customer document. -->

# Music Lesson Scheduling API
For music teachers to schedule, view, reschedule, and cancel their students' lessons. Uses in-memory storage, initially empty.

## Data
Lesson record:
- `id`: string, server-set UUID
- `student_name`: string, 1-100 characters, required
- `instrument`: string, required, one of `piano`, `guitar`, `violin`, `drums`, `voice`
- `start_time`: string, required, ISO 8601 date-time in the future
- `duration_minutes`: integer, 15-120, default 60
- `status`: string, one of `scheduled`, `cancelled`, `completed`, default `scheduled`
- `owner_id`: string, server-set from the authenticated user
- `created_at`, `updated_at`: string, server-set ISO 8601 timestamps

## Endpoints
- `POST /lessons` — Create a lesson. Success: 201. Errors: 401 missing/invalid token, 409 overlapping lesson for same student, 422 invalid fields.
- `GET /lessons` — List the authenticated user's lessons, optionally filtered by `status` or `instrument`. Success: 200. Errors: 401.
- `GET /lessons/{id}` — Get one lesson by id. Success: 200. Errors: 401, 403 not owner, 404 not found.
- `PATCH /lessons/{id}` — Update `student_name`, `instrument`, `start_time`, `duration_minutes`, or `status`. Success: 200. Errors: 401, 403, 404, 409 overlapping lesson, 422 invalid fields or invalid status change.
- `POST /lessons/{id}/cancel` — Cancel a scheduled lesson. Success: 200. Errors: 401, 403, 404, 409 already cancelled or completed.
- `DELETE /lessons/{id}` — Delete a lesson. Success: 204. Errors: 401, 403, 404.

## Rules
- A student cannot have two `scheduled` lessons that overlap in time; overlapping creates return 409.
- Only `scheduled` lessons can be cancelled or marked `completed`; other transitions return 409 or 422.
- Lessons are owned by their creator; users cannot view, update, cancel, or delete another user's lessons.
- `start_time` must be in the future and `duration_minutes` must be 15-120, otherwise 422.

## Authentication
All endpoints require a bearer token using EmberForge's standard test tokens in the `Authorization: Bearer <token>` header. Missing or wrong tokens return 401. Records belong to the user who created them, as shown by `owner_id`.
