<!-- Written by Muse Ember for the EmberForge scale run; not a customer document. -->

# School Lunch Pre-Order API
Parents and school staff use it to pre-order school lunches for students. Use in-memory storage, initially empty.

## Data
Each lunch order has:
- `id`: string, server-set UUID
- `student_name`: string, 1-50 characters, required
- `grade`: integer, 1-12, required
- `menu_item`: string, required, one of `chicken`, `turkey`, `vegetarian`, `vegan`
- `quantity`: integer, 1-5, default 1
- `order_date`: string date `YYYY-MM-DD`, required, not in the past
- `status`: string, one of `pending`, `confirmed`, `cancelled`, default `pending`
- `owner_id`: string, server-set from the authenticated user
- `created_at`, `updated_at`: ISO 8601 timestamps, server-set

## Endpoints
1. `POST /lunch-orders` — Creates an order. Success: 201. Errors: 401 missing/invalid token, 409 duplicate active order for same student and date, 422 invalid fields.
2. `GET /lunch-orders` — Lists only the caller's orders. Success: 200. Errors: 401 missing/invalid token.
3. `GET /lunch-orders/{id}` — Gets one of the caller's orders. Success: 200. Errors: 401 missing/invalid token, 403 order belongs to another user, 404 order not found.
4. `PATCH /lunch-orders/{id}` — Updates `menu_item`, `quantity`, or `order_date` on a pending order. Success: 200. Errors: 401, 403, 404, 409 order is not pending, 422 invalid fields.
5. `POST /lunch-orders/{id}/cancel` — Cancels a pending or confirmed order, setting `status` to `cancelled`. Success: 200. Errors: 401, 403, 404, 409 order already cancelled.

## Rules
- A student may have only one non-cancelled order per `order_date`; a second attempt returns 409.
- Only `pending` orders can be edited; editing a `confirmed` or `cancelled` order returns 409.
- `order_date` in the past returns 422.
- Cancelled orders remain retrievable by their owner but cannot be edited or cancelled again.

## Authentication
All endpoints require a bearer token using EmberForge's standard test tokens. Missing or wrong tokens return 401. Records belong to the user who created them; users can list, view, edit, and cancel only their own orders, and accessing another user's order returns 403.
