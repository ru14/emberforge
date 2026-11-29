# Student Records API

A school office keeps student records. Use in-memory storage, initially empty.

## Data
A student has: id (server-assigned positive integer), name (2 to 80 characters), email (a valid
email address, unique across students), year (integer from 1 to 12) and gpa (number from 0.0
to 4.0, optional, defaults to null).

## Endpoints
- POST /students creates a student: 201 with the student; 409 if the email is already used;
  422 for missing or invalid fields or unexpected fields.
- GET /students lists all students; optional query parameter year filters by exact year.
- GET /students/{id}: 200, or 404 if unknown.
- PATCH /students/{id} updates name, year or gpa (not email): 200 with the student; 404 if
  unknown; 422 for invalid values, an empty update, or an attempt to change email.
- DELETE /students/{id}: 204 with no body, or 404 if unknown.

## Authentication
Every endpoint requires a bearer token (EmberForge's standard test tokens); missing or wrong
tokens get 401. Records are shared by the whole office: any signed-in user may manage any student.
