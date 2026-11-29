<!-- Written by Muse Ember for the EmberForge scale run; not a customer document. -->

# Lost and Found API
Lost and found office staff use it to log found items and mark them claimed by their owners. Use in-memory storage, initially empty.

## Data
Item: id (server-set string), description (string, 1-200 chars, required), category (enum: electronics, clothing, documents, keys, other; required), location_found (string, 1-100 chars, required), status (enum: found, claimed; default found), owner_id (server-set from token), created_at (server-set timestamp).

## Endpoints
- POST /items — Create an item. 201 on success. 401 missing/wrong token, 422 invalid or missing fields.
- GET /items — List items, optionally filtered by ?status=found|claimed. 200 on success. 401 missing/wrong token, 422 invalid status.
- GET /items/{id} — Get one item. 200 on success. 401 missing/wrong token, 404 not found.
- PATCH /items/{id} — Update description, category, location_found, or set status to claimed. 200 on success. 401 missing/wrong token, 403 not owner, 404 not found, 409 already claimed, 422 invalid fields.
- DELETE /items/{id} — Delete an item. 204 on success. 401 missing/wrong token, 403 not owner, 404 not found.

## Rules
- Only the owner who created an item can update or delete it; others get 403.
- An item with status claimed cannot be claimed again; a second attempt gets 409.
- Status can only change from found to claimed, never back to found.
- Description, category, and location_found are required on creation.

## Authentication
All endpoints need a bearer token using EmberForge's standard test tokens. Missing or wrong tokens get 401. Records belong to the user who created them (owner_id).
