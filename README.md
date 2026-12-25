# ServiceHub-Pro

ServiceHub Pro is an AI-powered, multi-tenant SaaS platform that connects customers, technicians, and service companies. Built with FastAPI, React, PostgreSQL, Redis, and AI integration, it provides smart service booking, technician management, secure payments, AI chatbot assistance, and business analytics.

> **Project status:** early development. Only the Phase 2 foundation exists (below). Everything else in the description is planned, not built. See [docs/architecture.md](docs/architecture.md) for the approved design.

## Implementation status

| Area | Status |
|---|---|
| Backend foundation (config, logging, error format, health endpoints, DB session, Alembic) | Implemented, 15 automated tests passing |
| CI workflow (lint, migrations, tests) | Written, not yet run on GitHub |
| Docker Compose dev environment | Written, config validated, **not yet run** |
| Authentication, RBAC, multi-tenancy | Planned (Phases 3-4) |
| Services, technicians, bookings, payments, reviews | Planned (Phases 5-6) |
| AI assistant | Planned (Phase 7) |
| React frontend | Planned (Phase 8) |
| Redis | Deferred until needed |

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

The test that talks to a real database is skipped automatically when PostgreSQL is not reachable at `DATABASE_URL`.

## Security notes

- `.env` is git-ignored. Never commit credentials or API keys.
- The development database password in `.env.example` is rejected when `ENVIRONMENT=production`.
