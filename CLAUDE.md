# CLAUDE.md — RollSync Backend Guide

Rules for AI tools and people working in this service. Follow them exactly so every change looks like it was written by one careful person on the team. The design behind them is `docs/architecture/01-system-design.md` in the RollSync docs repo (§8 is the code layout, §9 the business rules, §10 the API).

## 1. System Overview

- A **modular monolith**: one FastAPI API, one worker (APScheduler) and one PostgreSQL 16 database. No microservices, Redis, queues or MongoDB.
- Async all the way: SQLAlchemy 2 (async) on asyncpg, httpx for HTTP.
- The database is the only source of truth for stock (CP). Emails go through an outbox table written in the same transaction as the change.
- Entry points: `app/main.py` (`createApp`, the API), `app/worker.py` (scheduled jobs), `app/migrate.py` (SQL migrations).
- Config comes only from env vars through `app/core/config.py` (`deploy/.env.example` lists them). A new setting has a safe default, or the app refuses to start without it.

## 2. Commands

Run from the repo root:

- `uv sync` — install dependencies from `uv.lock`.
- `uv run uvicorn app.main:createApp --factory --reload` — run the API (docs at `/api/docs` locally).
- `uv run python -m app.worker` — run the scheduled jobs.
- `uv run python -m app.migrate` — apply pending SQL migrations.
- `uv run python -m app.export_openapi --out ../fe-rollsync/openapi/openapi.json` — write the OpenAPI document (no server or database needed); the frontend's `yarn api:update` runs it and regenerates its types.
- `uv run python -m app.cli create-admin --email … --name …` — add an admin (asks for the password); `… reset-2fa --email …` — turn off a user's 2FA. Both are audited as the system.
- `uv run ruff check . && uv run ruff format --check . && uv run mypy app tests && uv run lint-imports && uv run pytest` — the checks CI runs. Tests need Docker (testcontainers starts a real Postgres). Locally the app needs a Postgres 16 that `DATABASE_URL` points at.

## 3. How to Work

Read before you write. This section governs every change, no matter how small.

### 3.1 Golden files — mirror these

When adding or changing a feature, open these first and copy their shape. New code must be indistinguishable in structure from them:

1. [routes/route_health.py](app/routes/route_health.py) — a thin router returning `RestResponse[...]` through `sendSuccessResponse`.
2. [repositories/base_repository.py](app/repositories/base_repository.py) — the base every repository extends.
3. [jobs/base_job.py](app/jobs/base_job.py) — a job is a `ScheduledJob` run by `JobRunner.runLocked`.
4. [core/errors/domain.py](app/core/errors/domain.py) and [core/response/factory.py](app/core/response/factory.py) — how errors and answers are shaped.
5. The users chain — [route_users.py](app/routes/route_users.py) → [deps_users.py](app/dependencies/deps_users.py) → [service_users.py](app/services/service_users.py) → [repo_users.py](app/repositories/repo_users.py) → [model_users.py](app/models/model_users.py): route guards, an input dataclass, one transaction per action, row locks, audit with `{old, new}`.
6. [tests/conftest.py](tests/conftest.py) and [tests/support/](tests/support/) — every test gets a fresh migrated database (cloned from a template) and signed-in clients per role (`adminClient`, `staffClient`, `viewerClient`).

7. The rolls chain — the golden chain for stock work: [route_rolls.py](app/routes/route_rolls.py) → [deps_rolls.py](app/dependencies/deps_rolls.py) → [service_rolls.py](app/services/service_rolls.py) (reads) and [service_roll_edits.py](app/services/service_roll_edits.py) (changes) → [repo_rolls.py](app/repositories/repo_rolls.py). It shows list filters as a dependency (`Filters`, `Order`), counts and page from one `GROUP BY`, an edit with `version` (stale → `ConflictError` with `data.version`), status moves through `RollStateMachine`, and `actions` in a detail answer so the screen never guesses the rules.
8. [services/service_roll_state.py](app/services/service_roll_state.py) — `RollStateMachine` (the only code that changes a roll's status, from `ROLL_TRANSITIONS`) and `RollEditPolicy` (which fields a role may edit by status). A new move (hold, dispatch, …) adds a `Transition` and, when made by hand, a `MOVE_PERMISSIONS` entry.

### 3.2 Workflow discipline

- **Reuse before writing.** Before adding any helper, search `app/core/`, `app/pkg/utils/`, `app/constants/` and the target layer for one that already does it. **Duplicating existing logic is a defect** — extend or extract the existing helper instead.
- **Smallest correct diff.** Change only what the task requires. No drive-by refactors, renames or reformatting of untouched code; if you spot unrelated debt, mention it, don't fix it silently.
- **Finish the wiring — always.** A new class does not exist until it is reachable end to end: its interface and class written, built in `dependencies/deps_<area>.py`, its route mounted in `api/v1.py`, its job listed in `worker.py`, its errors in `core/errors/domain.py`, its constants in `app/constants/`. Walk the checklist in section 16 before calling any feature done.
- **Leave nothing behind.** A delivered change contains no dead code, no unused imports, no unreferenced functions or classes, no commented-out blocks, no `TODO`/placeholder stubs and no debug prints. Replaced code is deleted, not commented out.

## 4. Architecture and Layering

Code is grouped **by layer**, one file per business area, named `<layer>_<area>.py`. Dependency direction is strict and one-way:

```
route (routes/) → service (services/) → repository (repositories/) → model (models/) → PostgreSQL
                       ↘ pkg/ clients (AI, OCR, files, Excel, PDF, mail, 2FA)
```

| Folder | Holds | Never |
| --- | --- | --- |
| `routes/route_<area>.py` | Endpoints only: declare the path, check the permission, call **one** service method, return `RestResponse` or a file | Business rules, SQL, try/except |
| `services/service_<area>.py` | Business rules, the state machine, **one transaction per action** (`transaction(session)`), the audit call | FastAPI or HTTP types, status codes, raw SQL |
| `repositories/repo_<area>.py` | SQL through SQLAlchemy, one focused query per method; returns models, `None` for "not found" | Commit, decide, raise domain errors |
| `models/model_<area>.py` | SQLAlchemy tables (camelCase attributes mapped to snake_case columns) | Behaviour |
| `schemas/schema_<area>.py` | Pydantic request and response models (camelCase fields) | Database access |
| `dependencies/deps_<area>.py` | `Depends` providers that build a service with its repositories and clients, returning the **interface** | Logic |
| `jobs/job_<area>.py` | `ScheduledJob`s that call one service method | Repositories, SQL |
| `core/` | Config, database, migrator, logs, errors, middleware, response envelope, permissions, pagination | Business rules |
| `pkg/` | Reusable building blocks behind interfaces (`LlmClient`, `FileStore`, `Mailer`, `PdfRenderer`, Excel, 2FA, utils) | Importing any app code |
| `constants/const_<area>.py` | UPPER_CASE constant values | Importing any app code |

- A service uses its own repository, other **services**, and `pkg` clients — never another area's repository.
- Service imports go one way (`audit, settings, notify, users, mfa` → `masters, pricing, stock_levels` → `rolls` → `inward, packing_lists, holds, counts` → `offers, dispatch` → `loads` → `alerts, reports`).
- `import-linter` (in `pyproject.toml`) fails the build on a wrong import. Violating this layering is a bug, even if it works.
- A file past ~400 lines is split by sub-area (`service_dispatch.py` + `service_returns.py`).

```python
# routes/route_holds.py — routes stay this thin


# Create a hold on the chosen rolls for one customer.
@router.post("", dependencies=[Depends(require(Permission.MANAGE_HOLDS))])
async def createHold(
    body: HoldCreateIn,
    service: Annotated[HoldServiceInf, Depends(getHoldService)],
) -> RestResponse[HoldOut]:
    return sendSuccessResponse(await service.createHold(body))
```

## 5. OOP Design — Mandatory

Services, repositories and `pkg` clients are **classes**, not module-level functions.

- Each service, repository and client has an ABC interface (`HoldServiceInf`, `HoldRepositoryInf`, `FileStore`) with `@abstractmethod` stubs, written in the same file above the concrete class. Callers and `Depends` providers depend on the interface.
- Dependencies (repositories, other services, clients, the logger) come in through `__init__` and are built in `dependencies/deps_<area>.py` — never created inside methods and never global.
- Keep classes small and single-purpose; prefer composition over inheritance (ABCs and `BaseRepository` are the only inheritance in use).
- Swappable implementations sit behind one interface: `S3FileStore | LocalFileStore`, `OpenRouterClient | FakeLlmClient`, `SesMailer | SmtpMailer | FakeMailer`.

```python
class HoldServiceInf(ABC):
    @abstractmethod
    async def createHold(self, request: HoldCreateIn) -> HoldOut: ...


# Creates, extends and releases holds, recording each change in the audit log.
class HoldService(HoldServiceInf):
    def __init__(self, dependencies: HoldServiceDependencies) -> None:
        self.holds = dependencies.holds
        self.rolls = dependencies.rolls
        self.audit = dependencies.audit
        self.logger = dependencies.logger
```

## 6. Naming and Function Rules — Mandatory

- **No underscores in names we choose.** Functions, methods, variables, parameters, attributes, Pydantic fields and ORM attributes are **camelCase** — `createHold`, `rollNo`, `clientRequestId`. Never snake_case, never a leading underscore (no `_helper`): use the interface to control the public surface, not naming.
- Underscores remain only where Python, SQL or a library requires them: file and package names (`route_holds.py`), UPPER_CASE constants, dunder methods (`__init__`), database tables and columns (`roll_no`), env vars, and names a library dictates (`model_config`, `type_annotation_map`, pytest's `tmp_path`).
- Classes are PascalCase. Interfaces end in `Inf`. Tests are `testWhatHappens` in `test_<layer>_<area>.py` files.
- **One function does exactly one task.** If it validates _and_ queries _and_ maps, split it. Roughly ≤ 30 lines.
- **More than 2 parameters → pass an object.** A small `@dataclass(frozen=True)` or Pydantic model (`MigrationOptions`, `LogOptions`, `PageLimitDefaults`). `self` doesn't count.
- Type-hint every parameter and return value. `mypy --strict` must pass.

```python
# BAD: snake_case, leading underscore, 4 positional parameters, mixed concerns
async def _extend_hold(self, hold_id, days, user_id, reason): ...


# GOOD: an input object and one camelCase method per task
@dataclass(frozen=True)
class HoldExtension:
    holdId: int
    newExpiry: datetime
    reason: str


# Move the hold's expiry, record it in the audit log. Raises ResourceNotFound
# when the hold doesn't exist and ConflictError when it is no longer active.
async def extendHold(self, extension: HoldExtension) -> HoldOut:
    hold = await self.loadActiveHold(extension.holdId)
    return await self.saveExtension(hold, extension)
```

## 7. Constants — Mandatory

- Every fixed value lives in `app/constants/const_<area>.py` with an UPPER_CASE name and a `#` comment above it saying what it is and why it has that value. No magic numbers or strings in code.
- `app/constants/` imports nothing else from the app, so every layer may use it. `pkg/` can't import it: a `pkg` class takes its values through its constructor (see `PageLimitResolver`).
- Values a client may change at run time are **settings rows** (`hold_default_days`, `dispatch_variance_warn_pct`), not constants. Values that differ per environment are **env settings** in `core/config.py`.
- SQL the code runs verbatim is a constant too (`MIGRATION_READ_STATE_SQL`), never built with f-strings.

## 8. Comments and Documentation — Mandatory

- Every class and function gets a **`#` doc comment block directly above its definition** stating what it does and, when not obvious, its inputs, outputs and the errors it raises. A trivially named one-liner (`def dispose`) may skip it.
- **This project uses `#` comments above the signature instead of docstrings.** Never write `"""docstrings"""` — do not mix the two styles.
- Modules with a non-trivial flow get a short `#` header block at the top of the file.
- **Never narrate steps inside a function body.** If a block needs narration, extract it into a named function whose comment explains it. Inline comments only for a real constraint the code can't express (a vendor quirk, a Postgres rule).
- Never write banner or divider comments (`# -------- Reads --------`). If a file needs dividers to stay navigable, it is doing too much — split it.

```python
# BAD: docstring, plus narration inside the body
async def releaseHold(self, holdId: int) -> None:
    """Release the hold."""
    # lock the rolls first
    ...


# GOOD: the comment above says what, in which order, and what it raises.


# Release every roll of the hold back to available, in one transaction. Rolls
# are locked in id order so two releases never deadlock. Raises
# ResourceNotFound when the hold doesn't exist.
async def releaseHold(self, holdId: int) -> None:
    async with transaction(self.session):
        hold = await self.loadHold(holdId)
        await self.returnRollsToStock(hold)
```

## 9. Errors and Responses

- Every error the API returns is a typed exception: `AppException` (`core/errors/base.py`) with `code` (UPPER_SNAKE), `httpStatus`, a default message and optional `data`. HTTP-level ones are in `core/errors/http.py`, the rest in `core/errors/domain.py`. Reuse before creating; a new one sets all three class attributes.
- Services and validators **raise**; `ExceptionMiddleware` (`core/middleware/exception_middleware.py`) renders every failure as the envelope and logs it once with where it was raised. Routes never build error JSON and never catch-and-swallow.
- `ErrorMapper` (`core/errors/mapper.py`) is the **only** place that knows library exceptions (FastAPI, Pydantic, SQLAlchemy, Postgres SQLSTATEs via `PostgresErrors`). An unknown exception becomes `INTERNAL_SERVER_ERROR`, and its text never reaches the client.
- Every JSON answer is `RestResponse {code, message, data}`. Success is code `"00000"` through `sendSuccessResponse(...)`; a list returns `Page[T]` (`{items, total, page, pages}`) as `data`. Never return a raw dict from a route.
- A file download returns `sendFileResponse(FileDownload(...))` — the bytes with a download name, not the envelope. A stored file or a big generated one (an Excel export) is streamed with `sendStreamResponse(FileStream(...))`: open stored files with `UploadService.open(StoredDownload(...))`, build workbooks with `pkg/excel/xlsx_writer.py` into a `SpooledTemporaryFile` on a worker thread (see `service_reports.py`), never in memory whole. Files are always served through the API with a permission check, never by a public link.
- Field problems are raised with `ValidationError.ofField(field, reason)` or `ValidationError.ofFields([FieldProblem(...), ...])` (every bad field at once, the first one's reason as the message). Never build `{"field", "reason"}` dicts by hand.
- Repositories return `None` for "not found"; the service raises `ResourceNotFound`. A storage failure is wrapped with `raise DomainError(...) from err`.

```python
# Return the hold, or raise ResourceNotFound when it doesn't exist.
async def getHold(self, holdId: int) -> HoldOut:
    hold = await self.holds.get(holdId)
    if hold is None:
        raise ResourceNotFound("Hold not found")
    return HoldOut.model_validate(hold)
```

## 10. API Conventions

- Every path starts with `/api/v1` (`app/constants/const_app.py`). Bodies are JSON with **camelCase** fields; database columns stay snake_case.
- Error codes in use: `VALIDATION_ERROR` 400, `UNAUTHORIZED` 401, `FORBIDDEN` 403, `STEP_UP_REQUIRED` 403, `RESOURCE_NOT_FOUND` 404, `METHOD_NOT_ALLOWED` 405, `CONFLICT` 409, `SWAP_CHECK_REQUIRED` 409, `FILE_TOO_LARGE` 413, `RATE_LIMITED` 429, `SERVICE_UNAVAILABLE` 503, `INTERNAL_SERVER_ERROR` 500.
- Lists take `?page=&limit=` through the `pageParams` dependency (default 50, at most 200). A filter that takes several values is a repeated query param (`?film=A&film=B`, at most `ROLL_FILTER_MAX_VALUES`); an empty value means "none" (`FILTER_NONE_VALUE`).
- A PATCH body extends `PatchModel`: only sent fields count, `null` clears a field in `clearableFields`, and `controlFields` (`version`, `reason`) don't count as a change, so a body with nothing else is refused. Sending only unchanged values saves nothing and keeps the version.
- Roll fields are read with `FieldReader` (`services/service_roll_fields.py`) — the same rules for a delivery file's cells and a roll edit, so "1,250.5 kg" means the same in both. Never write a second parser.
- A setting of kind `list` (`SettingRule(SETTING_LIST, maxLength, maxItems)`) is read with `SettingsService.getTextList`; items are saved trimmed and must differ ignoring case.
- Create calls carry `clientRequestId` (and scans `clientScanId`): a repeat returns the first result. Edits carry `version` and are refused when it is stale. (This starts with holds and inwards; users and master lists have neither column, and their unique emails and names answer a repeat with `CONFLICT`.)
- Every route declares an auth rule from `dependencies/deps_auth.py`: `require(Permission.X)`, `requireStepUp(Permission.X)` for risky actions (system design §11), or `allowStages(...)` for the routes that finish signing in. Only the health routes and `POST /auth/login` are public; `tests/api/test_route_guards.py` fails on any other route without a rule.
- The signed-in caller comes from the route's guard (`context: Annotated[AuthContext, Depends(require(...))]`); pass `context.actor()` to the service. Never take a user id for "who did it" from the body.
- Uploads: `POST /inwards/drafts` (built), `POST /ocr/pages`, `POST /packing-lists` (to come). Originals go to the `FileStore`; the database stores only the file key, name, size and SHA-256.
- A new upload: a multipart route (a Form model that subclasses the JSON model with `extra="ignore"`, plus `UploadFile`), an `UploadKind` (folder, file types) for `UploadService.check` → `store` → `remove`, and limits from config (`MAX_UPLOAD_MB`, `IMPORT_*`), never from code. `BodySizeLimitMiddleware` refuses a body over the limit with `FILE_TOO_LARGE` (`data.maxMb`) before it is read; `FileInspector` re-checks the real size. Report a problem with the file itself with `fileProblem(message)` (field `file`), so the screen shows it under the file. Messages that count things are `(singular, plural)` pairs used through `pluralOf`. Spreadsheets are read with `pkg/excel` (streamed, a batch at a time, in a worker thread), never loaded whole.

## 11. Logging

- Use the `AppLogger` interface from `app.core.logs` (`getLogger(name)`), given to classes through `__init__`. Never `print`, never `logging.getLogger`, never import structlog outside `core/logs`.
- Log with a short lowercase message and camelCase fields: `self.logger.info("hold created", holdId=hold.id, rolls=len(rollIds))`. Every line already carries service, env, host, pid, file:line:function, a UTC timestamp and the request ID.
- Log once per failure, at the layer with the most context (usually the service; the exception middleware logs everything that reaches it). `info` for state changes, `warning` for refused or degraded-but-recovered paths, `error`/`exception` for failures.
- Never log secrets, passwords, session tokens, 2FA codes or prices sent to viewers.

## 12. Database and Migrations

- All database access goes through repository classes. Queries are parameterised; never build SQL from strings.
- One business action = one transaction, opened by the service with `transaction(session)`. A service called inside another's transaction joins it; only the outermost block commits. The helper services (audit, notify, settings, sessions) never open one. Rolls are locked with `SELECT … FOR UPDATE` in id order. Check affected rows where correctness depends on it.
- Something that must be saved even though the call then fails (a failed-login count, a wrong 2FA code) is decided inside the transaction and raised after it ends — see `AuthService.login`.
- Batch reads instead of N+1 loops; paginate anything that can return many rows.
- Schema changes ship only as a migration pair in `migrations/postgres/`: `<YYYYMMDDHHMMSS>_<name>.up.sql` and `.down.sql`, applied by `python -m app.migrate` (`core/migrator.py`, `schema_migrations` table with `version` and `dirty`). Never change schema from code. A file starting with `-- migrate:no-transaction` runs outside a transaction (only for `CREATE INDEX CONCURRENTLY`; no DO blocks or function bodies in it).
- Migration style: UPPER-CASE keywords, aligned columns, a `--` comment above each column, index or constraint that says why, index names `<table>_<what>_idx` / `_uq`, and every `.down.sql` undoing exactly its `.up.sql`.
- **Unlike some sibling services, our migrations keep CHECK constraints, triggers and functions** where stock safety depends on them (offer freeze, loading-list scan triggers, no-overlap prices, `next_own_roll_no()`). Business rules still live in services; the database rules are the last guard.
- The API and worker log in as `rollsync_app`, set up by `deploy/db/roles.sql` (run by `deploy.sh` after every migration). New tables get read/write grants automatically; a new insert-only or never-deleted table adds its `REVOKE` line there in the same change.
- Migrations are expand → migrate → contract, so the previous release still runs on the new schema.

## 13. Coding Style and General Principles

Rules stated above (one task per function, parameter objects, thin routes, transactions, logging, constants) are not repeated here.

- **Modular and reusable** — shared logic goes into `core/`, `pkg/utils/` or a shared service, never copied.
- **Mutation and optionality** — don't mutate arguments; return new values. Model optional data as `T | None` with explicit `None` checks. Never use mutable default arguments.
- **Object creation** — Pydantic models and dataclasses for data, classes for behaviour. Complex objects get a constructor or a `fromSettings`-style classmethod.
- **Linting and formatting** — `ruff check`, `ruff format`, `mypy --strict` and `lint-imports` must pass. Never ignore a finding.
- **Error handling** — raise typed exceptions, keep the cause with `from err`, never bare `except:`, never swallow, never use exceptions for normal control flow. The exception middleware and `JobRunner` are the only places that catch `Exception`.
- **Resource lifetime** — sessions, connections, files and HTTP clients are opened with `async with` / `with` so they close on error paths too.
- **Concurrency** — never call blocking I/O in async code (offload WeasyPrint, openpyxl and pypdfium2 work to a thread); bound concurrency; give every loop a clear exit; set a timeout on every external call (OpenRouter, SES, SMTP, S3).
- **Testing** — pytest with `@pytest.mark.parametrize` for table-driven cases; service tests use fake repositories and clients at their interfaces; repository tests run against a real Postgres; cover error paths, not just the happy path.
- **No global state** — no module-level mutable state; everything flows through injected dependencies and parameters.
- **Security** — validate every input with Pydantic and the service rules; permission check on every route; hash passwords with bcrypt; never log or echo secrets.
- **Performance** — measure before optimising.

## 14. Never Do This

Hard prohibitions. If a change needs one of these, the design is wrong — stop and restructure.

- Never wrap a whole function body in `try/except` — catch the specific exception around the specific call that raises it.
- Never use bare `except:` or `except Exception: pass`.
- Never silence tooling with `# type: ignore`, `# noqa` or any lint-ignore comment — fix the cause.
- Never add a dependency without asking first; work with what `pyproject.toml` provides.
- Never build speculative abstractions ("we might need it later").
- Never pass raw dicts between layers — use schemas, models or input dataclasses.
- Never write a second copy of logic that already exists.
- Never leave dead code: unused imports, unreferenced functions, commented-out blocks, `TODO` stubs or debug prints.
- Never write banner or divider comments.
- Never leave wiring incomplete: a service no `deps_*` builds, a route not mounted, a job not listed, or an error type nothing raises.
- Never keep module-level mutable state or create dependencies inside methods.
- Never use snake_case or a leading underscore for a function, method, variable, parameter or attribute.
- Never change a roll's status outside `RollStateMachine` (`services/service_roll_state.py`), and never change stock from a scan: only Finalize, Approve or a desktop action does.
- Lock in one order: a loading list or a stock count, an offer, then holds (id order, `HoldRollMover.lockHolds`), then rolls with `RollRepository.lockMany` (id order). Hold changes move rolls only through `HoldRollMover` (`services/service_hold_moves.py`), which bumps each roll's version and writes the movement with its `hold_id`. A dispatch locks the rolls' holds, then the rolls, re-reads the holders (a new hold in between is a conflict), and hands the holds over with `HoldRollMover.handOver` (items released as `dispatched`, empty holds closed as `dispatched`); cancel and take-backs move rolls back with `return` moves, and a take-back also sets `dispatch_items.returned_at`, so a later cancel still shows which rolls came back before it.
- Status changes are audited with `changedFields` of the state before and after (offers: `offerStateOf`; holds: status and rolls; dispatches: status, rolls and kg still out), not only a sentence.
- Rolls go out only through `DispatchWriter` (`services/service_dispatch_writer.py`): a desktop dispatch and a loading list's Finalize both call `write`, which checks the invoice, expires due holds, locks holds then rolls, runs `DispatchChecker` (a roll on another active loading list can't go: `ROLL_ON_LOAD`), adds the items, moves the rolls and hands their holds over.
- Loading lists (`service_loads*.py`, `service_load_finalize.py`): scanning never changes a roll's status; a scan only puts a roll on the truck, which locks it to that list (the `load_scans_roll_one_active_load` index): holds (`HoldRollMover`), offers (`OfferLinePricer`), other lists and desktop dispatch all refuse it ("On loading list L-…", `loadedRefusalsOf`). Every scan is stored with its answer (`result`, `reason`, `message`) so a retry with the same `clientScanId` gets the first answer back. Scans of one list take turns on the list's row lock (list, then roll). An available roll of the same spec as a held roll not loaded yet answers `SWAP_CHECK_REQUIRED` (409, nothing stored) until the phone sends `swapForRollId` and `swapReason`. Finalize writes the dispatch and a `dispatch_swaps` row for each swap whose held roll didn't go too; the dispatch then `needsReview` (cancel refused with `DISPATCH_REVIEW_FIRST`) and every admin gets the urgent `dispatch_review` email (`ReviewNotices`). Unscanned held rolls stay on hold. A finalized or abandoned list keeps the number it expected (`dispatch_loads.expected_rolls`), as its hold changes afterwards. An admin decides each swap (`SwapReviewService`): `confirm` releases the held roll (item reason `swapped`), `both_went` adds it to the dispatch, `investigate` marks it missing (item reason `missing`); admins mark it found later (`POST /rolls/{id}/found`).
- Stock counts (`service_count*.py`): only people with `scan_counts` see them (viewers don't); "scanned" counts each roll, and each unknown code, once (`rollsCountedOf`); one open at a time (`lockStarting` advisory lock), scans locked for share on the count, nothing changes at close: the variance is worked out by `varianceOf` (`service_count_variance.py`) and frozen in `stock_count_results` with `expected_rolls` on the count, and admins get the `count_waiting` email. Only approval changes stock, in one transaction (count, holds, rolls): each row takes its fix (sent, or the first of `choicesOf`), rolls whose status changed since close must take `no_change` (`COUNT_ROLL_MOVED`), a held roll is released first (item reason `missing`), every move carries `count_id`, and a new bay is audited per roll (`roll.locate`), which the roll's history shows with its edits (`ROLL_FIELD_CHANGE_ACTIONS`). A recount is a new count whose expected set is `stock_count_targets`.
- Packing-list check (`service_reconciliation.py`, matching in `service_recon_matching.py`, pure): an Excel/CSV list is read with the inward reader's `FieldReader` (mill numbers, ditto marks) and matched per roll on the mill's roll number (`receivedOf`: `roll_no`, or `mill_roll_no` when RollSync numbered the roll; never `supplier_roll_no`, which is the batch number shared by many rolls) with `matchKey` (spaces, dots, slashes, dashes and case ignored) or per spec when it has no roll numbers. Spec differences come before weight; weight is compared on the list's basis (`receivedKgOf`: scale is gross, mill net + core = gross) against the film's tolerance (`films.weight_tolerance_pct`, else the setting). Uploading again replaces the confirmed list (old one cancelled, its lines superseded). Only admins decide; a `reject` writes the roll off through `RollStateMachine` (reason `RECON_REJECT_REASON`), so it must still be available. An inward's supplier can't change once it has a list (`INWARD_HAS_PACKING_LIST`). The claim sheet is a letterhead PDF of the claimed lines (`ClaimSheetMaker`); like issuing an offer, it is refused until the letterhead is filled in (`LetterheadService.readyLetterhead`).
- 2FA follows the `mfa_mode` setting (`MfaMode`: off, optional, admins, everyone), read on each request into `AuthContext.mfaMode`. `asksForCode` decides sign-in and step-up (off asks no one, even users who set it up); `mustSetUpMfa` decides who must set it up. `/auth/me` returns `mfaMode`.
- Overview and Reports are open to everyone signed in; stock-count figures stay with `scan_counts`. Closing stock is live for today, read from the month-end `stock_snapshots` when the day is a month end and no supplier is asked for (group or filter), else rebuilt from movements (`roll_status_as_of`). Period summaries are capped at `REPORT_MAX_RANGE_DAYS`. Every report has an `.xlsx`.
- Offer candidates leave out rolls on a truck (`RollFilters.offTrucks`).
- An issued offer is frozen by the `offers_guard` trigger: its lines are priced again at issue (`OfferLinePricer`), then the PDF and WhatsApp PNG are drawn and stored under digest keys with their SHA-256 (`OfferFreezer`). An offer never reserves stock; holding from it (`HoldCreateIn.offerId`, `OfferAcceptance`) marks it accepted. Emails to customers go through `NotifyService.queueExternal` (no preferences or quiet hours); stored files ride along in the payload's `attachments`.

## 15. Background Jobs

- A job is a `ScheduledJob(name, trigger, run)` built by a factory in `jobs/job_<area>.py`, listed in `buildJobs()` in `worker.py`, and run by `JobRunner.runLocked` under its own advisory lock. Its `run` builds its service (builders in `dependencies/`, never repositories directly) and calls one method with the session it is given.
- Every job is safe to run twice and logs its outcome. Job names are camelCase (`holdExpiry`, `outboxDispatch`, `stockSnapshot`, `staleDrafts`).
- `staleDrafts` (every 15 minutes) removes unconfirmed delivery drafts older than `IMPORT_DRAFT_RETENTION_HOURS`, and drafts stuck reading (a crashed upload), with their stored files.
- `holdExpiry` (every minute) ends holds past their expiry in batches (`FOR UPDATE SKIP LOCKED`): each roll gets an `expire` move by the system (`user_id` NULL), the hold closes as `expired`, the audit log records it and whoever made the hold is told. Hold changes first expire the due holds of the rolls they touch (`HoldExpiryService.expireHolds`), so a roll in an expired hold can be held again at once. `holdWarnings` (every 5 minutes) warns about holds ending within `alert_hold_expiring_hours`, once per hold and expiry (an open row in `alerts`, closed when the hold closes or its expiry changes).
- `offerExpiry` (hourly) marks issued and sent offers past `valid_until` (IST) as `expired`, in batches (`FOR UPDATE SKIP LOCKED`), audited as the system.
- `loadAbandon` (every 15 minutes) abandons open loading lists with no scan or change for `load_abandon_hours`, in batches (`FOR UPDATE SKIP LOCKED`), audited as the system (`abandoned_by` NULL). Rolls stay as they are.
- `stockAlerts` (hourly) opens a `low_stock` alert per stock level whose free rolls or kg fall below it (email to every active user) and closes it once stock is `recover_margin_pct` above the level; it also reads `v_integrity_issues` and opens or refreshes one urgent `integrity` alert for admins, closed when clean. `digest` (every 5 minutes) sends the daily summary once a day within `DIGEST_WINDOW` after `digest_time` (deduped on `digest:<date>`); the digest is on by default for admins only (`ADMIN_DEFAULT_KINDS`). `stockSnapshot` (00:20) writes last month's closing stock into `stock_snapshots` once (on conflict do nothing).
- An admin override at dispatch emails the other active admins (`override_used`, `HoldNotices.overrideUsed`).
- A notice that is useless after some time sets `Notice.expiresAt` (the hold's end for "ends soon"): it is never held for quiet hours past it, and is given up on if still unsent then.
- Messages are never sent inside a request: the service calls `NotifyService.queue(recipient, Notice(...))` in its transaction (one outbox row per channel the user gets that kind on) and the `outboxDispatch` job sends it.
- A new message = a kind in `notification_kinds` (migration), a `TEMPLATE_*` constant, and `app/templates/email/<template>.txt` + `.html` (add its sample values to `TEMPLATE_SAMPLES` in `tests/unit/services/test_notify_rules.py`, or to `UNTIMED_SAMPLES` when it shows no time). A new channel = one `ChannelSender` class registered in `buildChannelRegistry` and added to `LIVE_CHANNELS`; a new email provider = one `Mailer` adapter in `pkg/mail`.
- Never hold a transaction open while calling a provider: claim in one short transaction, send, then record in another.

## 16. Adding a New Feature (Checklist)

1. Migration pair in `migrations/postgres/` if the schema changes.
2. Model in `models/model_<area>.py` (camelCase attributes mapped to the columns); import it in `models/__init__.py`.
3. Schemas in `schemas/schema_<area>.py`.
4. Repository interface + class in `repositories/repo_<area>.py`, extending `BaseRepository`.
5. Service interface + class in `services/service_<area>.py`; errors in `core/errors/domain.py`; constants in `constants/const_<area>.py`.
6. `Depends` provider in `dependencies/deps_<area>.py` returning the interface.
7. Router in `routes/route_<area>.py` with a permission on every route; mount it in `api/v1.py`.
8. Jobs (if any) in `jobs/job_<area>.py`, listed in `worker.py`.
9. Tests: service with fakes, repository against Postgres, routes through the app.
10. If the API changed, run `yarn api:update` in fe-rollsync so its types match.
11. Re-read the final diff: wiring complete end to end, no duplicated logic, no dead code, all checks pass.

## 17. Evolving This Guide

When a new pattern is introduced (a middleware, a shared helper, a response style), add a short section here saying where it lives and when to use it. This file must describe how the repo works **today**.
