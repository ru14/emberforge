<!-- Written by Muse Ember for the EmberForge scale run; not a customer document. -->

# Recipe Box API
Cafe staff use it to save, find, and update recipes they create. Use in-memory storage, initially empty.

## Data
Recipe: `id` (string, server-set UUID), `owner_id` (string, server-set from token), `title` (string, 1-100 chars, required), `ingredients` (string, 1-1000 chars, required), `instructions` (string, 1-2000 chars, required), `prep_time_minutes` (integer, 0-1440, required), `servings` (integer, 1-100, default 1), `difficulty` (string, `easy|medium|hard`, default `easy`), `created_at` and `updated_at` (ISO timestamps, server-set).

## Endpoints
- `POST /recipes` — create a recipe. 201 on success; 401 missing/invalid token; 409 duplicate title; 422 invalid or missing fields.
- `GET /recipes` — list caller's recipes, optional `?difficulty=easy|medium|hard`. 200 on success; 401; 422 invalid difficulty.
- `GET /recipes/{id}` — get one recipe. 200 on success; 401; 403 not owner; 404 not found.
- `PATCH /recipes/{id}` — update title, ingredients, instructions, prep_time_minutes, servings, or difficulty. 200 on success; 401; 403; 404; 409 duplicate title; 422 invalid fields.
- `DELETE /recipes/{id}` — delete a recipe. 204 on success; 401; 403; 404.
- `POST /recipes/{id}/duplicate` — copy a recipe with title plus ` (copy)`. 201 on success; 401; 403; 404; 409 duplicate title.

## Rules
- Title is unique per owner, case-insensitive.
- Maximum 100 recipes per owner; creating more returns 422.
- Only the owner can view, update, duplicate, or delete a recipe.
- `PATCH` updates `updated_at` and cannot change `id`, `owner_id`, or `created_at`.

## Authentication
All endpoints require a bearer token using EmberForge's standard test tokens. Missing or wrong tokens get 401. Records belong to the user who created them; `owner_id` is set from the token and cannot be supplied by the client.
