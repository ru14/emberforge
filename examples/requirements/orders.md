# Order Management API

Customers place orders that move through a fixed lifecycle. Use in-memory storage.

## Data
An order has: id (server-assigned positive integer), customer (the signed-in user, set by the
server), items (1 to 20 items, each with sku (1 to 30 characters), quantity (integer 1 to 100)
and unit_price (positive number, at most two decimal places)), total (sum of quantity times
unit_price, computed by the server, exact to two decimals) and status.

## Lifecycle
status starts as "pending". Allowed transitions only:
pending -> paid, pending -> cancelled, paid -> shipped, paid -> cancelled, shipped -> delivered.
Any other transition, including to the same status, returns 409. delivered and cancelled are final.

## Endpoints
- POST /orders creates an order for the signed-in user: 201 with status pending and the total;
  422 for invalid items or unexpected fields (the client may not set status or total).
- GET /orders lists the signed-in user's orders only; optional status filter.
- GET /orders/{id}: 200 for its customer; 403 for others; 404 if unknown.
- POST /orders/{id}/transition with {"to": "<status>"}: 200 with the updated order; 403 if not
  the customer; 404 if unknown; 409 for a transition the lifecycle does not allow; 422 for a
  value that is not a known status.

## Authentication
Every endpoint requires a bearer token (EmberForge's standard test tokens); otherwise 401.
