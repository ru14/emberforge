# Bookstore Catalogue API

An online bookstore's catalogue. Use in-memory storage, initially empty.

## Data
A book has: id (server-assigned positive integer), title (1 to 200 characters), author (1 to 100
characters), isbn (exactly 13 digits, unique), price (positive number, at most two decimal
places), genre (one of: fiction, non-fiction, science, history, children) and stock (integer, 0
or more, default 0).

## Endpoints
- POST /books adds a book: 201; 409 for a duplicate isbn; 422 for invalid or unexpected fields.
- GET /books searches the catalogue. Optional query parameters, all combined with AND:
  q (case-insensitive substring of title or author), genre (exact), min_price and max_price
  (inclusive), in_stock (true returns only books with stock above 0). Returns a JSON array,
  empty if nothing matches; 422 if min_price is greater than max_price.
- GET /books/{id}: 200 or 404.
- PATCH /books/{id} updates title, author, price, genre or stock: 200; 404; 422 for invalid
  values, an empty update or an attempt to change isbn.
- DELETE /books/{id}: 204 or 404.

## Authentication
GET endpoints are public. POST, PATCH and DELETE require a bearer token (EmberForge's standard
test tokens), else 401. The catalogue is shared: any signed-in user may manage any book.
