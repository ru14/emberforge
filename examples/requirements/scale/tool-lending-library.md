<!-- Written by Muse Ember for the EmberForge scale run; not a customer document. -->

# Tool Lending Library API
For members of a neighbourhood tool lending library to list tools they own and borrow tools from others. Use in-memory storage, initially empty.

## Data
**Tool:** `id` (server-set UUID), `ownerId` (server-set from token), `name` (string, 1-80 chars, required), `category` (enum: `power`, `hand`, `garden`, required), `condition` (enum: `good`, `fair`, `needs_repair`, default `good`), `available` (boolean, default `true`), `createdAt` (server-set timestamp).

**Loan:** `id` (server-set UUID), `toolId` (required), `borrowerId` (server-set from token), `lentAt` (server-set timestamp), `dueDate` (timestamp, 1-14 days after `lentAt`), `returnedAt` (timestamp or `null`, default `null`).

## Endpoints
- `POST /tools` — Create a tool. Success: 201. Errors: 401 missing/invalid token, 422 invalid/missing fields.
- `GET /tools` — List all tools, optionally filtered by `category` and `available` query params. Success: 200. Errors: 401.
- `GET /tools/{id}` — Get one tool. Success: 200. Errors: 401, 404 not found.
- `PATCH /tools/{id}` — Update own tool's `name`, `category`, or `condition`. Success: 200. Errors: 401, 403 not owner, 404, 422 invalid fields.
- `POST /tools/{id}/lend` — Borrow an available tool, creates a loan with `dueDate` in body. Success: 201. Errors: 401, 404, 409 already lent/unavailable, 422 invalid `dueDate`.
- `POST /tools/{id}/return` — Return a tool with an active loan. Success: 200. Errors: 401, 403 not the borrower, 404, 409 no active loan.
- `GET /loans` — List the current user's loans. Success: 200. Errors: 401.

## Rules
- A tool with an active loan (returnedAt is null) cannot be lent again and has `available=false`; returning it sets `available=true` and `returnedAt`.
- Only the tool's owner can update it; only the borrower can return their loan.
- A user cannot lend a tool they own to themselves (409).
- Loan `dueDate` must be 1-14 days after lending, otherwise 422.

## Authentication
All endpoints require a bearer token using EmberForge's standard test tokens (`test-token-user-1`, `test-token-user-2`). Missing or wrong tokens get 401. Records belong to the user who created them: tools belong to their owner, loans belong to their borrower.
