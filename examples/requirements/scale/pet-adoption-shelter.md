<!-- Written by Muse Ember for the EmberForge scale run; not a customer document. -->

# Pet Adoption Shelter API
Shelter staff use it to manage pets available for adoption and mark them adopted. Use in-memory storage, initially empty.

## Data
Pet record:
- `id`: string UUID, server-set
- `name`: string, 1-50 characters, required
- `species`: string, required, one of `dog`, `cat`, `rabbit`, `bird`, `other`
- `age_months`: integer, 0-360, required
- `gender`: string, required, one of `male`, `female`, `unknown`
- `status`: string, one of `available`, `adopted`, default `available`
- `description`: string, 0-500 characters, optional, default `""`
- `created_by`: string, server-set from the token
- `created_at`, `updated_at`: ISO 8601 timestamps, server-set

## Endpoints
- `POST /pets` — Create a pet. Success: 201. Errors: 401 missing/invalid token, 409 duplicate name and species for this user, 422 invalid or missing fields.
- `GET /pets` — List the caller's pets, optionally filtered by `?status=` or `?species=`. Success: 200. Errors: 401, 422 invalid filter value.
- `GET /pets/{id}` — Get one pet. Success: 200. Errors: 401, 403 not the owner, 404 not found.
- `PATCH /pets/{id}` — Update `name`, `age_months`, or `description` only. Success: 200. Errors: 401, 403 not the owner, 404, 422 invalid fields.
- `POST /pets/{id}/adopt` — Mark an available pet as `adopted`. Success: 200. Errors: 401, 403 not the owner, 404, 409 already adopted.
- `DELETE /pets/{id}` — Delete a pet. Success: 204. Errors: 401, 403 not the owner, 404.

## Rules
1. A pet belongs to its creator; only that user can view, update, adopt, or delete it.
2. Adoption is final: an `adopted` pet cannot be adopted again (409) and its status cannot be changed by `PATCH`.
3. `name` plus `species` must be unique per user, case-insensitive; duplicates return 409.
4. A user may own at most 100 pets; the 101st create returns 422.

## Authentication
All endpoints require `Authorization: Bearer <token>` using EmberForge's standard test tokens. Missing or wrong tokens return 401. Records belong to the user who created them, recorded in `created_by`.
