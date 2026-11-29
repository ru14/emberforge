# Team Documents API with Roles

A team shares documents under role-based permissions. Use in-memory storage, initially empty.

## Users and roles
EmberForge's two standard test users have fixed roles: alice is an "admin" and bob is a
"member". Requests without a valid bearer token get 401.

## Data
A document has: id (server-assigned positive integer), title (1 to 120 characters), body
(0 to 5000 characters), owner (the user who created it, set by the server) and archived
(boolean, false when created).

## Permissions
- Admins and members may create documents and read every document.
- A member may change or archive only documents they own; an admin may change or archive any.
- Only an admin may delete a document; a member gets 403 even for their own.
- GET /me returns {"user": name, "role": role} for the signed-in user.

## Endpoints
- POST /documents: 201; 422 for invalid or unexpected fields.
- GET /documents lists documents; archived ones are left out unless include_archived=true.
- GET /documents/{id}: 200 or 404.
- PATCH /documents/{id} changes title or body: 200; 403 by the permissions above; 404; 422.
- POST /documents/{id}/archive: 200 with archived true; 403 by the permissions above; 404;
  409 if already archived.
- DELETE /documents/{id}: 204 for an admin; 403 for a member; 404 if unknown.
