# Inventory Management API

Build a REST API using Python and FastAPI for a small business to manage product inventory.

## Data model

Each product must contain:

- id: Automatically generated positive integer.
- name: Required string, between 3 and 100 characters.
- sku: Required, unique, non-empty product identifier.
- price: Positive number, with a maximum of two decimal places.
- quantity: Non-negative integer.
- category: Required string, between 1 and 50 characters.

Use in-memory storage. The inventory should initially be empty.

## API endpoints

### POST /products
Create a product.
- Return HTTP 201 for successful creation.
- Return HTTP 409 if the SKU already exists.
- Return HTTP 422 for missing or invalid fields.
- Do not allow clients to assign the product ID.

### GET /products
Return all products as a JSON array.

Support optional query parameters:
- category: Filter by exact category.
- min_price: Minimum product price, inclusive.
- max_price: Maximum product price, inclusive.

Return HTTP 422 if the minimum price exceeds the maximum price.
Return an empty array if no products match.

### GET /products/{id}
Retrieve a product by ID.
- Return HTTP 200 if the product exists.
- Return HTTP 404 if the product does not exist.

### PATCH /products/{id}
Update the product name, price or category.
- Return the updated product with HTTP 200.
- Return HTTP 404 for an unknown product.
- Return HTTP 422 for invalid values, empty updates or attempts to modify restricted fields.
- Product ID, SKU and quantity cannot be modified through this endpoint.
- If any field is invalid, the entire update must be rejected without changing the product.

### POST /products/{id}/sell
Accept a JSON request containing a positive integer quantity.
- Reduce available inventory by the requested quantity.
- Return the updated product with HTTP 200.
- Return HTTP 409 when requested quantity exceeds available stock.
- Return HTTP 404 for an unknown product.
- Return HTTP 422 for zero, negative or invalid quantities.
- Inventory must remain unchanged after a rejected transaction.

### POST /products/{id}/restock
Accept a JSON request containing a positive integer quantity.
- Increase available inventory.
- Return the updated product with HTTP 200.
- Return HTTP 404 for an unknown product.
- Return HTTP 422 for zero, negative or invalid quantities.

### DELETE /products/{id}
Delete an existing product.
- Return HTTP 204 with no response body.
- Return HTTP 404 if the product does not exist.

## Authentication

All POST, PATCH and DELETE endpoints require bearer-token authentication, using EmberForge's
standard fixed test tokens (for local testing only).

- Missing or incorrect tokens must return HTTP 401.
- GET endpoints must remain publicly accessible.
- Rejected requests must not modify inventory.
- Products are shared business inventory: any authenticated user may manage any product.

## General requirements

- Reject unexpected request fields.
- Reject malformed JSON.
- Do not accept boolean or fractional values for integer quantities.
- Do not allow inventory to become negative.
- Return consistent JSON error responses.
- Generate OpenAPI documentation.
- Do not use external services or network connections.
- Do not expose server tracebacks in API responses.

## Acceptance criteria

1. A valid product can be created and retrieved.
2. Duplicate SKUs are rejected.
3. Missing and invalid fields are rejected.
4. Product filtering returns only matching records.
5. Invalid price ranges are rejected.
6. Selling products correctly reduces inventory.
7. Selling more than available stock is rejected without changing inventory.
8. Restocking correctly increases inventory.
9. Unauthorized requests cannot modify inventory.
10. Invalid updates leave all existing product values unchanged.
11. Deleted products cannot be retrieved.
12. Restricted fields cannot be modified.
13. Integer quantities reject boolean and fractional inputs.
14. Selling the exact available quantity succeeds and leaves zero stock.
15. Unknown product IDs return HTTP 404.
