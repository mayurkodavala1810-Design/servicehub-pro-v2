# ServiceHub-Pro

ServiceHub Pro is an AI-powered, multi-tenant SaaS platform that connects customers, technicians, and service companies. Built with FastAPI, React, PostgreSQL, Redis, and AI integration, it provides smart service booking, technician management, secure payments, AI chatbot assistance, and business analytics.

> **Project status:** early development. Only the Phase 2 foundation exists (below). Everything else in the description is planned, not built. See [docs/architecture.md](docs/architecture.md) for the approved design.

## Implementation status

| Area | Status |
|---|---|
| Backend foundation (config, logging, error format, health endpoints, DB session, Alembic) | Implemented and verified (CI green) |
| CI workflow (lint, migrations, tests) | Passing on GitHub |
| Docker Compose dev environment | Verified: containers healthy, `/health/ready` returns OK |
| Authentication: register (customer), login, refresh rotation with reuse detection, logout, `/me`; Argon2id; central permissions | Implemented, 49 automated tests passing (CI result pending first run) |
| Multi-tenancy: tenant management (platform admin), staff management (tenant admin), PostgreSQL row-level security on `tenants` and `tenant_memberships`, restricted DB role | Implemented, 86 automated tests passing (14 run against real PostgreSQL); CI result pending first run |
| Service catalog (categories, services, public marketplace search), technician profiles and skills, customer addresses; row-level security on every new table | Implemented (Phase 5A), 114 automated tests passing locally (27 on real PostgreSQL); CI result pending first run |
| Bookings: create, confirm, assign, accept/reject, start, complete, cancel; state machine; append-only history; price and address snapshots; row-level security | Implemented (Phase 5B), 304 automated tests passing locally (45 on real PostgreSQL); CI result pending first run |
| Payments, reviews (6) | Planned |
| AI assistant | Planned (Phase 7) |
| React frontend | Planned (Phase 8) |
| Redis | Deferred until needed |

## Authentication API (`/api/v1/auth`)

| Endpoint | Purpose |
|---|---|
| `POST /register` | Self-service customer signup (staff are created by admins, Phase 4) |
| `POST /login` | Returns a 15-minute access token and a 7-day rotating refresh token |
| `POST /refresh` | Exchanges a refresh token for a new pair; replaying an old one revokes the session |
| `POST /logout` | Revokes the refresh-token family (idempotent) |
| `GET /me` | The verified caller: id, role, tenant |

Not done yet: login rate limiting, password reset, email verification, refresh tokens in httpOnly cookies.

## Multi-tenancy API

| Endpoint | Who | Purpose |
|---|---|---|
| `POST/GET /api/v1/tenants`, `GET/PATCH /api/v1/tenants/{id}` | Platform admin | Create a company with its first admin, list, rename, suspend/reactivate |
| `POST/GET /api/v1/tenant/members`, `PATCH /api/v1/tenant/members/{id}` | Tenant admin | Create technicians/admins, list, deactivate staff in **their own** tenant |

Create the first platform administrator (prompts for a password):

```bash
docker compose exec backend python -m app.cli create-platform-admin you@example.com "Your Name"
```

Isolation is enforced twice: queries filter by the caller's verified tenant, and PostgreSQL row-level
security independently hides other tenants' rows (see [docs/architecture.md](docs/architecture.md)).
Rows other tenants own are indistinguishable from rows that do not exist (404).

## Catalog, technicians and addresses API (Phase 5A)

| Endpoint | Who | Purpose |
|---|---|---|
| `GET /api/v1/catalog/services?q=&tenant=&limit=&offset=`, `GET /api/v1/catalog/services/{id}` | Anyone (no login) | Marketplace: ACTIVE services of ACTIVE companies in ACTIVE categories only |
| `POST/GET/PATCH /api/v1/tenant/categories`, `POST/GET/PATCH /api/v1/tenant/services` | Tenant admin | Manage own catalog (prices are integer minor units, e.g. `49900` = 499.00) |
| `GET /api/v1/tenant/technicians[/{id}]`, `PATCH .../{id}` (verify, availability), `PUT .../{id}/skills` | Tenant admin | Manage own technicians; skills must be categories of the same tenant |
| `GET/PATCH /api/v1/technician/me` | Technician | Own phone, bio, availability (a technician cannot verify themselves) |
| `POST/GET /api/v1/addresses`, `DELETE /api/v1/addresses/{id}` | Customer | Own saved addresses (max 10) |

Creating a TECHNICIAN member now also creates a `pending` technician profile.

## Bookings API (Phase 5B)

Status flow: `PENDING -> CONFIRMED -> ASSIGNED -> ACCEPTED -> IN_PROGRESS -> COMPLETED`. A technician can hand an ASSIGNED job back (`ASSIGNED -> CONFIRMED`). `PENDING`, `CONFIRMED`, `ASSIGNED` and `ACCEPTED` bookings can be cancelled; nothing can be cancelled once work has started.

| Endpoint | Who | Purpose |
|---|---|---|
| `POST /api/v1/bookings` (`service_id`, `address_id`, `scheduled_at`, `notes`) | Customer | Book a service at one of your saved addresses. Tenant, price and status are never accepted from the client |
| `GET /api/v1/bookings[?status=]`, `GET /api/v1/bookings/{id}`, `POST /api/v1/bookings/{id}/cancel` | Customer | Own bookings, with status history |
| `GET /api/v1/tenant/bookings[?status=&technician_id=]`, `GET .../{id}` | Tenant admin | The company's bookings (customer name and email visible) |
| `POST /api/v1/tenant/bookings/{id}/confirm`, `/assign` (`technician_id`), `/unassign`, `/cancel` | Tenant admin | Assignment needs a technician who is verified, available and skilled in the service's category |
| `GET /api/v1/technician/jobs[?status=]`, `GET .../{id}` | Technician | Only jobs assigned to you (customer name and address, never email) |
| `POST /api/v1/technician/jobs/{id}/accept`, `/reject`, `/start`, `/complete` | Technician | Work the job |

Invalid moves return `409 invalid_transition`; someone else's booking looks like a missing one (`404`).

Known limits: payments and reviews are not built yet and each will need its own policy in its
migration. Bookings have no reschedule endpoint and no notifications yet. The database guarantees *who* may change a booking and that finished bookings and booking details never change; the *order* of moves (for example, skipping ACCEPTED) is enforced by the application's state machine, not by the database. `users` and `refresh_tokens` have no row-level security (application-layer checks
only). No audit log, login rate limiting, password reset or email verification yet.

## Repository layout

```
backend/    FastAPI app (app/), Alembic migrations (alembic/), tests (tests/)
frontend/   React app (added in Phase 8)
docs/       Architecture and project documentation
```

## Run the backend with Docker (recommended)

```bash
cp .env.example .env
docker compose up --build
```

- API: http://localhost:8000 , docs: http://localhost:8000/docs
- Liveness: http://localhost:8000/health/live , readiness (checks the database): http://localhost:8000/health/ready

## Run the backend without Docker

You need Python 3.11+ and a PostgreSQL 16 database matching `DATABASE_URL`.

Linux / macOS / Codespaces:

```bash
cp .env.example .env
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
alembic upgrade head
uvicorn app.main:app --reload
```

Windows PowerShell:

```powershell
Copy-Item .env.example .env
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
alembic upgrade head
uvicorn app.main:app --reload
```

## Quality checks (run from `backend/`)

```bash
ruff check .
ruff format --check .
alembic upgrade head
pytest
```

The row-level-security tests need a PostgreSQL server where `DATABASE_URL` (the owner role) may create
databases and roles; they create and drop a throwaway database and are skipped if none is reachable.
Other tests run on in-memory SQLite.

## Security notes

- `.env` is git-ignored. Never commit credentials or API keys.
- The development database password in `.env.example` is rejected when `ENVIRONMENT=production`.
