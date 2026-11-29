<!-- Written by Muse Ember for the EmberForge scale run; not a customer document. -->

# Event Ticket Allocation API
Organizers create events with a ticket pool, and users allocate tickets from those events. Uses in-memory storage, initially empty.

## Data
Event: `id` (server-set UUID), `owner_id` (server-set from token), `name` string 1-120 chars required, `venue` string 1-120 chars required, `starts_at` ISO 8601 datetime required, `total_tickets` integer 1-10000 required, `tickets_per_user` integer 1-100, default 4, `created_at`/`updated_at` server-set timestamps.

Allocation: `id` (server-set UUID), `event_id` (server-set from path), `user_id` (server-set from token), `quantity` integer 1-10 required, `status` string `allocated`|`cancelled`, default `allocated`, `created_at`/`updated_at` server-set timestamps.

## Endpoints
- `POST /events` — Create an event. 201 on success. 401 missing/invalid token, 422 invalid fields.
- `GET /events` — List all events. 200. 401.
- `GET /events/{id}` — Get one event. 200. 401, 404 not found.
- `POST /events/{id}/allocations` — Allocate tickets to the caller for an event. 201. 401, 404 event not found, 409 capacity exceeded, 422 invalid quantity.
- `GET /events/{id}/allocations` — List the caller's allocations for an event. 200. 401, 404 event not found.
- `DELETE /allocations/{id}` — Cancel an allocation. 200. 401, 403 not the owner, 404 not found, 409 already cancelled.

## Rules
- The sum of `allocated` quantities for an event never exceeds `total_tickets`; an over-allocation returns 409 and creates nothing.
- The sum per user per event never exceeds that event's `tickets_per_user`; excess returns 409.
- Cancelling sets `status` to `cancelled` and frees capacity for others.
- Only the allocation's owner can cancel it; other users get 403.

## Authentication
All endpoints require `Authorization: Bearer <token>` using EmberForge's standard test tokens (e.g. `emberforge-test-user-1`, `emberforge-test-user-2` for different users). Missing or wrong tokens get 401. Events and allocations belong to the user who created them; `owner_id`/`user_id` come from the token, never from the client.
