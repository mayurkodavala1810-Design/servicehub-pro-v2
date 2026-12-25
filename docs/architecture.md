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
