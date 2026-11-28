# Todo API requirements

- Users sign in with a bearer token. Requests without a valid token get 401.
- A user can create, list, read, update and delete their own todos.
- A todo has a title (1 to 100 characters) and a done flag (default false).
- Users can never read, change or delete another user's todo: that returns 403.
- Asking for a todo that does not exist returns 404.
- Invalid input returns 422.
