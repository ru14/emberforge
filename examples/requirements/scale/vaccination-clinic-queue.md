<!-- Written by Muse Ember for the EmberForge scale run; not a customer document. -->

# Vaccination Clinic Queue API
Clinic staff use it to add patients to the vaccination queue, track their status, and call the next patient. Uses in-memory storage, initially empty.

## Data
QueueEntry: id (server-set UUID), patient_name (string, 1-100 chars, required), vaccine_type (enum: Influenza, COVID-19, MMR, Tetanus, required), priority (enum: Standard, Urgent; default Standard), status (enum: Waiting, In_Progress, Completed, Cancelled; default Waiting, server-set on create), created_by (server-set from token), created_at, updated_at (server-set ISO 8601 timestamps).

## Endpoints
- POST /queue-entries — Create entry. 201 on success; 401 missing/invalid token; 422 invalid/missing fields.
- GET /queue-entries — List caller's entries, Urgent first then oldest first; optional ?status= filter. 200; 401; 422 invalid status filter.
- GET /queue-entries/{id} — Get one entry. 200; 401; 403 not owner; 404 not found.
- PATCH /queue-entries/{id} — Update priority and/or status. 200; 401; 403 not owner; 404; 409 invalid state change; 422 invalid fields.
- DELETE /queue-entries/{id} — Cancel entry (status=Cancelled). 200; 401; 403 not owner; 404; 409 already Completed/Cancelled.

## Rules
- At most one entry may be In_Progress at a time; second attempt returns 409.
- Completed and Cancelled are final; further PATCH/DELETE returns 409.
- Duplicate active entry (Waiting/In_Progress) for same patient_name and vaccine_type returns 409 on create.
- Only Waiting can move to In_Progress, and only In_Progress can move to Completed; other transitions return 409.

## Authentication
All endpoints require Authorization: Bearer <EmberForge standard test token>. Missing or wrong token returns 401. Records belong to the user who created them: created_by is set from token, and list/get/patch/delete only apply to own records, others get 403.
