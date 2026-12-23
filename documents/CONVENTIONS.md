# CONVENTIONS: Engineering Rules (Auditro Desktop `.exe`)

Version 0.3 | Read `PRD.md`, `ARCHITECTURE.md`, `TRD.md`, `RULES.md`, and `TASK.md` first. If code and documents disagree, stop and raise it.

## 1. Non-Negotiables

1. **Windows Desktop `.exe` only.** PySide6 + PyInstaller (`--onedir`) + Inno Setup. **No Docker, no Flask/Jinja/HTMX/Next.js, no SQLite, no Redis, no Celery, no Ollama.**
2. **Safe secrets in `.exe`.** Staff `.exe` holds **only** `SUPABASE_URL` and `SUPABASE_ANON_KEY`. Never embed `service_role`, Postgres passwords, Google SA keys, or mailbox passwords in code, `.spec`, or installers. Per-user secrets live in Windows Credential Manager (`keyring`).
3. **Supabase RLS is mandatory.** Every table has RLS enabled. Direct table `UPDATE` on `daily_tasks`, `tickets`, and `activity_log` is forbidden — use atomic RPCs (`claim_task`, `assign_task`, `approve_ticket`, etc.).
4. **Shared Task Visibility & Atomic Claiming.** When a task is assigned by admin or claimed by one staff member, `claim_task` guarantees exclusive ownership (`WHERE assigned_to IS NULL`) and all other active staff see who owns it.
5. **Admin Activity Trail is append-only.** Every significant mutation writes `activity_log` (immutable trigger + RLS).
6. **Optional OpenRouter AI is advisory-only & PII-redacted.** Pass all prompts through `core/pii_redactor.py`. AI output can only add `Info` notes or drafts — never decide pass/fail or compute money/VAT/PAN.
7. **Money is `Decimal`.** Never `float`. Store `NUMERIC(18,2)` and round half-up only where `RULES.md` specifies.
8. **No `eval`, `exec`, `pickle`, or `yaml.load`.** Use `yaml.safe_load` + Pydantic v2.
9. **Pure `rules/` and `core/` layers.** Zero PySide6, Supabase, network, file, or clock access inside `rules/`. Zero PySide6 imports outside `src/auditro/ui/`.
10. **No client data in logs.** Log IDs, event codes, and `correlation_id` only — never PANs, names, amounts, or document text.
11. **Every rule has passing and failing fixtures.** Tax values live in dated parameter files (`rules/params/`).
12. **Never trust OCR silently.** Carry `confidence` and `source` with every extracted value; low-confidence required fields go to the PySide6 Verification screen.
13. **Only released work enters trusted history.** A ticket must finish its approval plan and be released by a senior; the release transaction writes history atomically. History is immutable (`superseded_by`).
14. **UI thread stays responsive.** Run Supabase HTTP, OCR, PDF parsing, and OpenRouter calls on `QThreadPool` workers (`ui/workers.py`), never on the Qt main thread.
15. **Drive Link Gate has one evaluation path.** App and mail intake call the same Python `TicketService`, OCR/extraction, history, and rule engine. n8n does not decide results and must never use Execute Command.
16. **Automation secrets stay on the automation PC.** Only the headless worker and n8n there may access service-role or Google service credentials. The staff `.exe` uses its public anon key, user JWT, and per-user Drive OAuth only.
17. **Verify sender, client, and file together.** Email requests need a verified company-mail identity, an active exact profile match, client membership, and Drive parent-folder match. A client code in the subject alone grants no file access.
18. **No auto-submit from batch/watch intake.** Folder batches, watched scans, and Drive events run safety checks and show progress; staff still decide whether to submit or approve.
19. **Do not guess compliance schedules.** Store only partner/firm-approved BS deadlines and holiday rules. Mark unresolved dates `CONFIRM` and keep affected reminders disabled.
20. **Keep history and ticket lifecycle intact.** Batch duplicates are not approved history. Corrected work adds a new round to the same non-final ticket. Pass is never approval.
21. **Drive artifacts stay client-scoped and auditable.** Resolve the parent chain before downloading or uploading, compare pinned revision plus MD5 before review, create new output files without overwrite, and write checks/uploads/revision checks through the authenticated audit RPC. Never log URLs or file contents.

## 2. Python Style

- Python 3.12, type hints everywhere, `mypy --strict` on `core/`, `utils/`, `rules/`, `services/`.
- Format and lint with `ruff` (line length 100).
- Small single-purpose functions; dataclasses / Pydantic v2 models instead of untyped dicts.
- `snake_case` modules/functions, `PascalCase` classes, `UPPER_CASE` constants.
- Raise domain exceptions (`GateError`, `InvalidTransition`, `TaskAlreadyClaimedError`, `AccessDeniedError`), never bare `Exception`.
- Datetimes are timezone-aware UTC internally; display in `Asia/Kathmandu` and BS (`YYYY-MM-DD BS`).

## 3. PySide6 UI Rules

- All PySide6 imports live **only** under `src/auditro/ui/`.
- Views receive/send typed DTOs (`data/dtos.py`) via `services/` — never issue raw Supabase queries inside widgets.
- Every long-running action disables its trigger button, shows progress/busy state, and surfaces errors gracefully via non-blocking toast/banner or dialog (never uncaught tracebacks).
- Keyboard accessible (`Tab` order, `Enter` submit, `Esc` close dialog, shortcuts in Verification view).
- Clean light theme QSS tokens in `src/auditro/ui/theme.py` (clear severity badges: Blocker red, Major orange, Minor amber, Info blue, Pass green).
- Use the local Lucide SVG icon set for navigation and actions; never use emoji or platform-default pictograms as UI icons.
- `Ctrl+K`, task comments, timers, notifications, document requests, calendar, batch, watch-folder, and handover controls use typed services. Search is RLS-filtered and must not log its query.

## 4. Supabase SQL & Migration Rules

- Every schema, trigger, RLS policy, or RPC change lives in numbered SQL files under `supabase/migrations/NNNN_<name>.sql`.
- Test RLS rules with `junior`, `senior`, `admin`, and **inactive** user tokens before merging.
- Use `WHERE assigned_to IS NULL` and row locks (`FOR UPDATE`) in RPCs to prevent race conditions.
- No manual table edits in Supabase Studio without mirroring into `supabase/migrations/`.

## 5. Git & Review

- Follow [GITHUB.md](GITHUB.md): `type(scope): imperative summary` (≤72 chars, no period).
- Stage specific files only (`git add <files>`). Never commit `.env`, API keys, `.exe` builds, `dist/`, or `build/`.
- Rule changes need peer review by another senior in addition to code review.

## 6. Definition of Done

A task is done when: code implemented in proper module boundary, tests pass (`ruff`, `mypy --strict`, `pytest`, `bandit`), Supabase migration added if schema changed, `activity_log` written for mutations, no PII in logs, no secrets leaked, and `TASK.md` checked off.

## 7. Instructions for Coding Agents

1. Work task by task per [TASK.md](TASK.md), milestone by milestone (`M0` → `M14`). M14 Phase 1 is owner-approved; implement one Task ID at a time and keep live Supabase/Drive/mail validation pending until it is run.
2. Never re-introduce Docker, Flask, Jinja2, HTMX, Redis, Celery, SQLite, or Ollama.
3. Never invent tax rates, thresholds, or deadlines — mark them `CONFIRM`.
4. Keep changes small and strictly inside the declared task scope.
5. Verify with fresh `ruff`, `mypy`, `pytest` output after edits and report honestly what could not be verified locally (e.g., live Supabase RLS if credentials aren't set).
