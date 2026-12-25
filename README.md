# RollSync backend

FastAPI modular monolith on PostgreSQL 16: one API, one worker, one database.
The design is in the RollSync docs: `docs/architecture/01-system-design.md` (§8 is the code layout).

## Layout

Code is grouped by layer, one file per business area, named `<layer>_<area>.py`:

| Folder | Holds |
| --- | --- |
| `app/routes/` | Endpoints only: read the request, check the permission, call one service |
| `app/services/` | Business rules, one transaction per action, the audit call |
| `app/repositories/` | SQL only, never commits |
| `app/models/` · `app/schemas/` | SQLAlchemy tables · Pydantic request and response models |
| `app/dependencies/` | `Depends` wiring that builds a service with its repositories |
| `app/jobs/` | Scheduled jobs, run by `app/worker.py` under advisory locks |
| `app/core/` | Config, database, migrator, logs, errors, middleware, response envelope, permissions, pagination (no business rules) |
| `app/constants/` | UPPER_CASE constant values, one file per area |
| `app/pkg/` | Reusable clients with no RollSync rules (AI, OCR, files, Excel, PDF, mail, 2FA) |

`import-linter` enforces these boundaries (see `pyproject.toml`). Coding rules are in `CLAUDE.md`.

## Run locally

```bash
brew install uv                       # once
uv sync                               # creates .venv from uv.lock
cp deploy/.env.example .env           # then fill in the three secrets and point DATABASE_URL at
                                      # your local Postgres 16 (any local container or install)
uv run python -m app.migrate
uv run uvicorn app.main:createApp --factory --reload    # http://localhost:8000/api/docs
uv run python -m app.worker                             # scheduled jobs, in another terminal
```

## Checks (the same ones CI runs)

```bash
uv run ruff check . && uv run ruff format --check .
uv run mypy app
uv run lint-imports
uv run pytest                          # needs Docker running (testcontainers)
```

## Migrations

Plain SQL pairs in `migrations/postgres/`: `<YYYYMMDDHHMMSS>_<name>.up.sql` and `.down.sql`.
`python -m app.migrate` applies every `.up.sql` newer than the version recorded in
`schema_migrations` (golang-migrate's table shape), under an advisory lock. A file that stops
halfway leaves the row `dirty`, and nothing more runs until it is fixed by hand. Start a file with
`-- migrate:no-transaction` for `CREATE INDEX CONCURRENTLY`.

Migrations are expand, then migrate, then contract, so the previous release still runs.

## Deploy

Merging to `main` deploys to staging, then to production after approval (GitHub Actions, AWS
Mumbai). Setting it up, step by step: [docs/deploy/aws-deployment.md](docs/deploy/aws-deployment.md).

`deploy/` holds the compose file, the Caddyfile, `deploy.sh <api|web> <tag>` (migrate, start, health
check, automatic roll back), `backup.sh`, and `aws/` (server first boot, the pipeline's server-side
script, IAM policies). On AWS the server's `.env` comes from SSM Parameter Store; on-prem, copy
`deploy/.env.example` to `.env` next to the compose file.
