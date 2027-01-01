# ServiceHub Pro: Architecture (approved Phase 1 design)

Status: **design approved; implementation in progress** (see the status table in the root README).

## Decisions

| Area | Decision |
|---|---|
| Style | Modular monolith: one FastAPI app, one module per business area |
| Backend | FastAPI, Pydantic v2, SQLAlchemy 2.x, Alembic, PostgreSQL 16, pytest, ruff |
| Frontend | React, TypeScript, Vite, Tailwind, React Router, TanStack Query, React Hook Form, Zod |
| Tenancy | Shared database, `tenant_id` on tenant-owned tables, PostgreSQL Row-Level Security as a second layer |
| Auth | Short-lived JWT access token, rotating refresh token, Argon2id password hashing |
| Customers | Marketplace model: one customer account can browse all active companies; each booking belongs to one tenant |
| AI | Provider adapter; local Ollama model is the default; hosted APIs can be swapped in |
| Payments | Mock/sandbox adapter first; Razorpay test mode later; verified server-side only |
| Redis | Deferred until measurements justify it |

## System diagram

```
React SPA (Vite)
      | HTTPS, Bearer JWT
      v
FastAPI /api/v1
 |- Middleware: request-id, logging, CORS
 |- Dependencies: authenticate -> resolve tenant from JWT -> check permission
 |- Routers (thin) -> Services (business rules) -> Repositories (SQL)
 |- AI layer: AIService -> ProviderAdapter -> Ollama / hosted API
 |- Notifications: DB-backed first, queue later
      |
      v
PostgreSQL (RLS on tenant tables; app connects as a restricted role)
```

## Tenant isolation rules

1. Tenant identity comes from the verified JWT and membership, never from a client-supplied `tenant_id`.
2. Each request runs in a transaction that sets `app.tenant_id` with `set_config(..., true)` (transaction-local, so it cannot leak across pooled connections).
3. RLS policies on every tenant table compare `tenant_id` with `current_setting('app.tenant_id')`.
4. The application connects as a role that is not the table owner, not a superuser and does not have `BYPASSRLS`. Migrations use a separate owner role.
5. Repositories also filter by `tenant_id` in code, so one missed filter cannot leak data.
6. Platform Super Admin endpoints use an explicit, audit-logged path.
7. Required tests: A cannot read B (404), A cannot write into B, and RLS still blocks with the app-level filter disabled.

## Roles

Roles are an enum (`CUSTOMER`, `TECHNICIAN`, `TENANT_ADMIN`, `PLATFORM_ADMIN`). Permissions are defined in one code module, never inline in routes. Frontend route guards are for usability only; every check is enforced on the backend.

## Tables (14)

`tenants`, `users` (global identity), `tenant_memberships` (user, tenant, role), `addresses`, `technicians`, `service_categories`, `services`, `bookings`, `booking_status_history`, `payments`, `reviews`, `notifications`, `ai_conversations` + `ai_messages`, `audit_logs`.

Deferred or folded in: roles/permissions tables (enum + code), technician skills (link to categories), refunds (payment status and fields for the MVP).

## Booking state machine

```
PENDING -> CONFIRMED -> ASSIGNED -> ACCEPTED -> IN_PROGRESS -> COMPLETED
ASSIGNED -> CONFIRMED                       (technician rejects; reassign)
PENDING | CONFIRMED | ASSIGNED | ACCEPTED -> CANCELLED
```

Every transition is validated in the service layer and recorded in `booking_status_history`.

## AI scope (first release)

Natural-language service discovery and a tenant-scoped FAQ/booking assistant. The model may call only a small set of authorized, read-only backend functions. It never writes SQL and never confirms bookings or payments. Keyword search is the fallback when the model is unavailable. Recommendations, categorization and RAG are future scope.

## Build phases

| Phase | Result |
|---|---|
| 2 Foundation | App boots, Postgres, Alembic, logging, health, Docker, CI |
| 3 Auth | Register/login/refresh, role checks |
| 4 Tenancy | Tenants, memberships, RLS, cross-tenant tests |
| 5 Core | Services, technicians, bookings + state machine |
| 6 Payments, reviews | Mock payments with idempotency, reviews |
| 7 AI | Adapter, assistant, fallback, mocked-provider tests |
| 8 Frontend | Customer, technician, admin screens |
| 9-12 | Redis if needed, security pass, deployment, documentation |

## Authentication design (Phase 3, implemented)

- Argon2id password hashes; an unknown email costs the same as a wrong password and returns the same error.
- Access token: HS256 JWT, 15 minutes, claims `sub`, `role`, optional `tid`, `iss`, `iat`, `exp`, `jti`. The algorithm is fixed server-side and `none` is rejected.
- The token is only a hint: every request re-checks the user, membership and tenant status in the database, so disabling any of them takes effect at once.
- Role and tenant are derived from the database at login. A client-supplied `tenant_id` can only select one of the user's own active memberships.
- Refresh tokens: random, stored as SHA-256 hashes, single-use. Presenting a rotated-out token revokes the whole family (theft response).
- Users with no memberships are customers; staff roles live on `tenant_memberships`; platform admin is a flag on `users`.

## Tenant isolation (Phase 4, implemented for `tenants` and `tenant_memberships`)

Two independent layers:

1. **Application layer.** The tenant comes from the verified token and the database (membership + tenant status are re-checked on every request). Services filter by `principal.tenant_id`. Request bodies have no `tenant_id` field.
2. **Database layer (PostgreSQL row-level security).** The API connects as `servicehub_app`: not a superuser, no `BYPASSRLS`, not the table owner. Migrations run as the owner. Tables use `ENABLE` and `FORCE ROW LEVEL SECURITY`.

How the database learns who is calling: after credentials are verified, `set_rls_context()` stores the user, tenant and platform flag on the session, and runs `set_config(..., is_local => true)`. The settings are transaction-local, so PostgreSQL clears them at commit or rollback and a pooled connection cannot carry them to another request. A SQLAlchemy `after_begin` hook re-applies them at the start of every transaction, so a service that commits mid-request stays scoped. With no context, every policy evaluates to "no rows".

Policies:

| Table | Read | Write |
|---|---|---|
| `tenant_memberships` | my tenant's rows, my own rows (needed at login), or platform admin | my tenant only, or platform admin |
| `tenants` | my tenant, tenants I am a member of, or platform admin | platform admin only |

`users` is a global identity table and has no policy. Adding a tenant-scoped table means adding its policy in the same migration.

Verified by tests on real PostgreSQL: the app role is unprivileged; no context returns nothing; Tenant A cannot read, insert, update, delete or move rows of Tenant B; context survives commits; context does not leak through a reused pooled connection; and an endpoint that forgets its tenant filter still cannot leak (RLS alone stops it). Turning RLS off makes 10 of those 14 tests fail, which shows they detect a regression.

Operational notes: creating the role needs superuser or `CREATEROLE` (the Docker and CI `POSTGRES_USER` is a superuser). On a managed database, create `servicehub_app` once by hand. The migration sets the role's password only when it creates the role and never overwrites an existing one, because a role is shared by every database on the server. To rotate it: `ALTER ROLE servicehub_app PASSWORD '...'`, then update `APP_DB_PASSWORD` and `APP_DATABASE_URL`. In production, `APP_DATABASE_URL` must differ from `DATABASE_URL` and the development passwords are rejected.


## Catalog, technicians and addresses (Phase 5A, implemented)

New tables, all with `ENABLE` + `FORCE ROW LEVEL SECURITY` in migration `0004`:

| Table | Read | Write |
|---|---|---|
| `service_categories` | my tenant, platform admin, or (active, and active tenant) for signed-in users / public-read | my tenant only (not even platform admin) |
| `services` | same, plus the category must be active | my tenant only |
| `technicians`, `technician_skills` | my tenant or platform admin; never public | my tenant only |
| `addresses` | the owning user only (not tenant admins, not platform admin, not public) | the owning user only |

Marketplace rule: an ACTIVE tenant's ACTIVE listings are public data. A signed-in user of any tenant, or an anonymous request (`app.public_read` transaction setting, set only by the public catalog routes), can read them; drafts, inactive rows and suspended tenants stay hidden. `tenants_read` was widened the same way, so the existing "Tenant B is invisible to Tenant A" tests now use a *suspended* tenant to prove hiding; memberships stay strictly isolated.

Same-tenant integrity is enforced by the database: composite foreign keys `(tenant_id, id)` make it impossible for a service to point at another tenant's category, or a technician skill to link across tenants, even through the owner connection. Money is stored as integer minor units with a CHECK that it is not negative.


## Bookings (Phase 5B, implemented)

Tables `bookings` and `booking_status_history`, migration `0005`. The API sets a verified `app.role` setting next to the user and tenant, so policies can tell a customer, a tenant admin and a technician apart.

| Who | Read | Write |
|---|---|---|
| Customer (no tenant context) | own bookings, across companies | create a PENDING, unassigned booking for themself for an active service; move their own booking to CANCELLED only |
| Tenant admin | all bookings of their company | update within their company |
| Technician | only bookings assigned to them | move their own job (ASSIGNED, ACCEPTED, IN_PROGRESS) to accepted / in progress / completed, or hand it back (CONFIRMED) |
| Platform admin | none (customer addresses are personal data) | none |
| Anyone | nobody can delete a booking |  |

History rows are readable wherever the booking is, insertable only as yourself with your own role, and can never be updated or deleted.

Database-level integrity (holds even if application code is wrong): composite foreign keys keep service and technician in the booking's tenant; a CHECK ties status to technician presence; a trigger makes tenant, customer, service, schedule, notes, price and address snapshot immutable and freezes COMPLETED and CANCELLED bookings.

Why hand-back keeps `technician_id`: PostgreSQL requires an updated row to remain visible to the user who updated it. If a technician cleared their own link, the update would be refused. So the row stays linked (status CONFIRMED) until the admin reassigns, un-assigns or cancels it; the API hides it from the technician immediately, and the database ends their access at that point.

The state machine lives in `app/modules/bookings/state_machine.py` as a table of (from, to) moves and the actors allowed to make each; a test checks all 7 x 7 x 3 combinations against it.
