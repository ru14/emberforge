# Expense Tracker API

Each user tracks their own expenses. Use in-memory storage, initially empty.

## Data
An expense has: id (server-assigned positive integer), amount (positive number, at most two
decimal places, at most 100000), category (one of: food, travel, housing, health, other),
date (a calendar date, YYYY-MM-DD), note (optional, at most 200 characters) and owner (the
user who created it, set by the server).

## Endpoints
- POST /expenses records an expense for the signed-in user: 201; 422 for invalid or
  unexpected fields.
- GET /expenses lists the signed-in user's expenses only; optional category filter and
  optional from and to dates (inclusive); 422 if from is after to.
- GET /expenses/summary returns {"total": number, "count": integer, "by_category": {category:
  total}} for the signed-in user's expenses, with the same optional filters. Totals are exact
  to two decimal places; a user with no expenses gets total 0, count 0 and an empty by_category.
- GET /expenses/{id}: 200 for the owner; 403 for another user's expense; 404 if unknown.
- DELETE /expenses/{id}: 204 for the owner; 403 for another user's; 404 if unknown.

## Authentication
Every endpoint requires a bearer token (EmberForge's standard test tokens); otherwise 401.
