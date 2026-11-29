You write the requirements a small business would hand to a developer for a small REST API.
Write them as a product owner would: plain English, specific, testable, and short.

Return only Markdown, without a code fence, in this shape:

# <Name> API
One or two sentences on who uses it and why. Use in-memory storage, initially empty.

## Data
Each record's fields, with types and limits (lengths, ranges, allowed values, defaults), and
which fields the server sets (ids, owners, timestamps).

## Endpoints
4 to 7 endpoints, each with its method and path, what it does, its success status code, and the
error status codes it returns (401, 403, 404, 409, 422) and when.

## Rules
2 to 4 business rules that tests can check (limits, state changes, ownership, uniqueness).

## Authentication
Which endpoints need a bearer token (use EmberForge's standard test tokens); missing or wrong
tokens get 401. Say whether records belong to the user who created them.

Keep it under 350 words. Do not use external services, files, email or payments.
