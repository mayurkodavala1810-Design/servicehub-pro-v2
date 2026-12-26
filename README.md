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
| Services, technicians, bookings, payments, reviews | Planned (Phases 5-6) |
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

Known limits: only `tenants` and `tenant_memberships` are tenant-scoped so far; each later table
(services, bookings, ...) must get its own policy in its migration. No audit log yet.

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
