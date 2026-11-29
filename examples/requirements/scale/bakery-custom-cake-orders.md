<!-- Written by Muse Ember for the EmberForge scale run; not a customer document. -->

# Bakery Cake Orders API
Bakery staff use this API to create and manage custom cake orders for pickup. Use in-memory storage, initially empty.

## Data
Each cake order has:
- `id`: string, server-set UUID
- `ownerId`: string, server-set from the authenticated user
- `customerName`: string, required, 1-80 characters
- `cakeType`: string, required, one of `vanilla`, `chocolate`, `red-velvet`, `lemon`
- `size`: string, required, one of `small`, `medium`, `large`
- `servings`: integer, required, 4-100
- `pickupDate`: string date `YYYY-MM-DD`, required, at least 2 days from today
- `notes`: string, optional, 0-200 characters, default `""`
- `status`: string, one of `pending`, `confirmed`, `completed`, `cancelled`, default `pending`
- `createdAt`, `updatedAt`: timestamps, server-set

## Endpoints
- `POST /cake-orders` — Create an order. Success: 201. Errors: 401 missing/invalid token, 422 invalid fields.
- `GET /cake-orders` — List the authenticated user's orders, optionally filtered by `?status=`. Success: 200. Errors: 401.
- `GET /cake-orders/{id}` — Get one order. Success: 200. Errors: 401, 403 if owned by another user, 404 if not found.
- `PATCH /cake-orders/{id}` — Update `status` and/or `notes`. Success: 200. Errors: 401, 403, 404, 409 if status change is not allowed, 422 invalid fields.
- `DELETE /cake-orders/{id}` — Delete a `pending` order. Success: 204. Errors: 401, 403, 404, 409 if not `pending`.

## Rules
1. Users can only see, update, and delete their own orders.
2. Allowed status changes are `pending` to `confirmed` or `cancelled`, and `confirmed` to `completed` or `cancelled`; all other changes return 409.
3. Orders with status `completed` or `cancelled` cannot be updated or deleted.
4. A user may have at most 10 orders with status `pending` or `confirmed`; creating an 11th returns 409.

## Authentication
All endpoints require a Bearer token using EmberForge's standard test tokens. Missing or wrong tokens return 401. Records belong to the user who created them, as shown by the server-set `ownerId`.
