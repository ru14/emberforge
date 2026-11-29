# Library Lending API

A small library lends books to members. Use in-memory storage, initially empty.

## Data
A book has: id (server-assigned positive integer), title (1 to 200 characters) and copies
(total copies owned, integer from 1 to 50). A loan has: id, book_id, borrower (the signed-in
user, set by the server), and returned (boolean, false when created).

## Endpoints
- POST /books adds a book: 201; 422 for invalid or unexpected fields.
- GET /books/{id}: 200 with the book and available (copies minus active loans); 404 if unknown.
- POST /books/{id}/borrow borrows one copy for the signed-in user: 201 with the loan; 404 for an
  unknown book; 409 if no copy is available; 409 if this user already has an active loan of
  this book; 409 if the user already has 3 active loans in total.
- POST /loans/{id}/return returns a loan: 200 with the loan, now returned; 404 if unknown;
  403 if the loan belongs to another user; 409 if already returned.
- GET /loans lists the signed-in user's loans only, newest first.

## Authentication
Every endpoint requires a bearer token (EmberForge's standard test tokens); otherwise 401.
Books are shared; loans belong to the user who borrowed.
