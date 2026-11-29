<!-- Written by Muse Ember for the EmberForge scale run; not a customer document. -->

# Farmers Market Vendor Stall API
Market managers and vendors use it to register and manage farmers market vendor stalls. Use in-memory storage, initially empty.

## Data
Stall record:
- `id`: string, server-set UUID
- `ownerUserId`: string, server-set from token
- `stallName`: string, 3-60 chars, required
- `vendorName`: string, 2-60 chars, required
- `marketDay`: string, required, one of `Wednesday`, `Saturday`, `Sunday`
- `stallSizeSqFt`: number, required, 10-500
- `productCategory`: string, required, one of `Produce`, `Bakery`, `Flowers`, `Crafts`, `Honey`, `Other`
- `status`: string, server-set, one of `Pending`, `Approved`, `Rejected`, `Suspended`; default `Pending`
- `createdAt`, `updatedAt`: timestamps, server-set ISO 8601

## Endpoints
- `POST /stalls` — Vendor creates a stall. Success: 201. Errors: 401 missing/invalid token, 409 duplicate `stallName` on same `marketDay`, 422 invalid/missing fields.
- `GET /stalls` — List stalls. Vendors list only their own; managers list all. Success: 200. Errors: 401 missing/invalid token.
- `GET /stalls/{id}` — Get one stall. Success: 200. Errors: 401 missing/invalid token, 403 not owner and not manager, 404 not found.
- `PATCH /stalls/{id}` — Owner updates `stallName`, `stallSizeSqFt`, `productCategory`. Success: 200. Errors: 401, 403 not owner, 404, 409 duplicate `stallName` on same `marketDay`, 422 invalid fields.
- `POST /stalls/{id}/approve` — Manager approves a `Pending` stall. Success: 200. Errors: 401, 403 not manager, 404, 409 stall not `Pending`.
- `POST /stalls/{id}/suspend` — Manager suspends an `Approved` stall. Success: 200. Errors: 401, 403 not manager, 404, 409 stall not `Approved`.

## Rules
- A vendor may own at most 3 stalls; creating a 4th returns 409.
- `stallName` must be unique per `marketDay`, case-insensitive.
- Only `Pending` stalls can be approved; only `Approved` stalls can be suspended.
- Vendors can edit only their own stalls, and only while `Pending` or `Rejected`; editing an `Approved` stall returns 409.

## Authentication
All endpoints require a bearer token using EmberForge's standard test tokens; missing or wrong tokens get 401. Records belong to the user who created them. Vendor tokens access only their own stalls; manager tokens can list all stalls and approve/suspend.
