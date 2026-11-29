<!-- Written by Muse Ember for the EmberForge scale run; not a customer document. -->

# Brewery Batch Log API
For brewers to log and track craft beer batches from brew day to bottling. Uses in-memory storage, initially empty.

## Data
Each batch has: `id` (server-set UUID), `name` (string, 1-80 chars, required), `style` (enum: IPA, Lager, Stout, Pilsner, Wheat, Sour, Other, required), `batch_size_liters` (number, 1-10000, required), `brew_date` (date, required, not in future), `status` (enum: Planned, Brewing, Fermenting, Ready, Bottled, Cancelled; default Planned), `abv_percent` (number, 0-15, default 0), `notes` (string, 0-500 chars, default empty), `owner_id` (server-set from token), `created_at` and `updated_at` (server-set timestamps).

## Endpoints
- `POST /batches` — Create a batch. Success: 201. Errors: 401 missing/invalid token, 422 invalid/missing fields.
- `GET /batches` — List the caller's batches, optionally filtered by `?status=`. Success: 200. Errors: 401.
- `GET /batches/{id}` — Get one batch. Success: 200. Errors: 401, 403 not owner, 404 not found.
- `PATCH /batches/{id}` — Update name, style, batch_size_liters, brew_date, abv_percent, notes, or status. Success: 200. Errors: 401, 403, 404, 409 invalid status transition or locked batch, 422 invalid fields.
- `DELETE /batches/{id}` — Delete a batch. Success: 204. Errors: 401, 403, 404, 409 if Bottled or Cancelled.

## Rules
- Batch `name` must be unique per owner, case-insensitive; duplicates return 409.
- Status may only move forward: Planned → Brewing → Fermenting → Ready → Bottled, or to Cancelled from any status except Bottled/Cancelled; other transitions return 409.
- Bottled and Cancelled batches cannot be edited or deleted; attempts return 409.
- A user may own at most 100 batches; creating more returns 422.

## Authentication
All endpoints require a bearer token using EmberForge's standard test tokens; missing or wrong tokens return 401. Records belong to the user who created them; users can only list, view, edit, and delete their own batches, and accessing another user's batch returns 403.
