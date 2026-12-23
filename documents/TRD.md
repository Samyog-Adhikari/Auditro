# TRD: Auditro Desktop Application (`.exe`)

Version 0.3 | Implements `PRD.md` using the structure in `ARCHITECTURE.md`

## 1. Technology Stack

| Layer | Choice | Why this one |
|---|---|---|
| Language & env | Python 3.12 + `uv` (`uv.lock`) | Fast reproducible installs; strong ecosystem for Excel, PDF, OCR, `Decimal` |
| Desktop UI | **PySide6 (Qt 6)** | Mature Windows UI, native tables/models, drag-and-drop, smooth `QGraphicsView` zoom/pan for OCR bbox verification |
| Packaging | **PyInstaller (`--onedir`) + Inno Setup** | Clean Windows `.exe` + installer; avoids `--onefile` startup lag & AV issues |
| Database / Auth / Realtime | **Supabase** (`supabase-py`, `httpx`, `realtime`) | Managed PostgreSQL + Auth + RLS + live task/activity updates. No SQLite, no Docker, no local DB |
| Secrets on laptop | **`keyring`** (Windows Credential Manager) | Stores Supabase refresh tokens and optional per-user OpenRouter key securely |
| Optional AI advisor | **`httpx`** → OpenRouter API (`:free` models) | Zero local RAM/storage (no Ollama); opt-in, PII-redacted, advisory `Info` only |
| Optional automation | **n8n** (free self-hosted, `npm install -g n8n` on 1 PC) | Gmail mailbox intake/replies, Google Drive watch, schedules, SLA alerts |
| Validation & rules | **Pydantic v2** + **PyYAML (`safe_load`)** | Single typed schema layer for settings, rules, submissions, DTOs, AI responses |
| Money & Nepali dates | `decimal.Decimal` + **`nepali-datetime`** | Exact money math (`NUMERIC(18,2)`); BS/AD conversion |
| Excel & Word | **`openpyxl`** + **`python-docx`** | Direct cell/named-range parsing (read-only), `.docx` tables |
| PDF text & images | **`pdfplumber`** + **`pypdfium2`** | Native PDF text/table extraction + fast permissive rasterization |
| OCR (local offline) | **Tesseract 5** (`tessdata_best` `eng`+`nep`) via `pytesseract` or CLI | Offline character recognition; bundled/configured cleanly |
| Image preprocessing | **`opencv-python-headless`**, **Pillow**, **`pillow-heif`**, **NumPy** | Deskew, perspective fix, denoise, adaptive threshold, HEIC phone photos |
| Fuzzy & stats | **`rapidfuzz`** + stdlib `statistics` / NumPy | Deterministic duplicate detection, median/MAD outlier checks |
| Outputs | **`reportlab`**, **`pypdf`**, **`openpyxl`** | `O2` findings PDF, `O3` XLSX workbook, `O4` annotated source, `O6` gate certificate |
| Google Drive | **`google-api-python-client`**, **`google-auth-oauthlib`** | Optional Drive doc picker & `GateOutput/` upload via user OAuth (or `n8n` SA) |
| Logging | **`structlog`** (local rotating JSON log) | `correlation_id` + PII redaction (`%LOCALAPPDATA%\Auditro\logs\`) |
| Testing | **`pytest`**, **`pytest-cov`**, **`pytest-qt`**, **`hypothesis`** | Unit, property, rule golden, and headless PySide6 UI tests |
| Quality tools | **`ruff`**, **`mypy --strict`**, **`bandit`**, **`pip-audit`** | Lint, strict typing, static security, dependency audit |

**Explicitly excluded:** Docker, Dockerfile, docker-compose, Flask, Gunicorn, Jinja2, HTMX, Pico CSS, Next.js, Redis, Celery, SQLite, Ollama, Caddy, systemd web services.

## 2. Repository Layout

```text
Auditro/
  pyproject.toml
  uv.lock
  .env.example                  # Non-secret template (SUPABASE_URL, SUPABASE_ANON_KEY, etc.)
  auditro.spec                  # PyInstaller --onedir spec
  installer/
    auditro.iss                 # Inno Setup installer script
  supabase/
    migrations/
      0001_core_schema.sql      # Tables, enums, triggers, indexes
      0002_rls_and_rpcs.sql     # Row-Level Security policies + atomic RPCs
    seed_dev.sql                # Optional dev sample data (no real client PII)
  rules/
    approval_matrix.yaml
    params/fy_2083_84.yaml
    bill/ruleset.yaml
    vat/ tds/ ...
  templates_xlsx/
    bill_v1.xlsx
  n8n/                          # Exported native n8n workflow JSONs (optional 1-PC automation)
    mail_intake.json
    drive_intake.json
    daily_task_generator.json
    sla_reminders.json
    threaded_reply.json
  src/auditro/
    __init__.py
    main.py                     # Desktop entry point (QApplication + Login)
    core/                       # Pure app primitives (NO PySide6, NO Supabase)
      config.py                 # Pydantic Settings (public URL + anon key + paths)
      exceptions.py             # Domain exceptions
      logging.py                # structlog JSON + PII redactor
      pii_redactor.py           # Pre-OpenRouter redaction helper
      state_machine.py          # Gate ticket transition table & guards
      task_state_machine.py     # Daily task transition table & guards
    utils/                      # Pure helpers (NO PySide6, NO Supabase)
      money.py                  # Decimal parse, round half-up, format
      dates_bs.py               # BS <-> AD, Asia/Kathmandu formatting
      words_np.py               # Lakh/crore amount-in-words checker
      hashing.py                # SHA-256 helpers
    rules/                      # 100% pure deterministic rule engine
      models.py
      loader.py
      engine.py
      checks/
    pipeline/                   # Local file processing (NO PySide6, NO Supabase)
      safety.py                 # Magic bytes, macro reject, zip/pixel guards, Defender CLI
      normalize.py              # Format router & bounded zip extractor
      ocr_preprocess.py         # OpenCV pipeline
      ocr_engine.py             # OcrEngine protocol + Tesseract 5 adapter
      classify.py               # Keyword scorer
      extract/                  # Profiles, anchors, patterns, confidence, parsers/<gate>.py
      history_stats.py          # Median, MAD, rapidfuzz, continuity
      outputs/                  # O2-O6 PDF/XLSX/annotated/certificate generators
    data/                       # Supabase & OS credential layer (NO PySide6)
      client.py                 # supabase-py client wrapper (anon key + user JWT)
      auth_store.py             # keyring token + OpenRouter key storage
      realtime.py               # Realtime subscription adapter -> callback/queue
      dtos.py                   # Frozen typed DTOs shared between services & ui
      repositories/             # profiles, clients, master_tasks, daily_tasks, tickets, history, activity
    services/                   # Business orchestration (UI-independent, testable)
      auth_service.py
      task_service.py           # Master CRUD, generate daily, atomic assign/claim/release
      activity_service.py       # Append/query immutable activity_log
      client_service.py
      ticket_service.py         # Check file -> persist round/findings -> diff
      approval_service.py       # Matrix + approve/return/waive/release
      drive_service.py          # Optional Drive OAuth upload/download
      report_service.py         # KPI queries & CSV export
      ai_advisor.py             # Optional OpenRouter free advisory call (PII-redacted)
    ui/                         # PySide6 GUI layer (ONLY place importing PySide6)
      app_window.py             # MainWindow, role-aware sidebar, status bar
      theme.py                  # Clean QSS light/dark tokens
      workers.py                # QRunnable / QThreadPool async bridge
      views/
        login_view.py
        activity_view.py        # Admin Activity Monitor (live)
        master_tasks_view.py    # Admin Master Task List CRUD
        daily_tasks_view.py     # Daily Board (Open / Mine / Others / Done)
        check_file_view.py      # Drag-drop local checker & dry-run
        tickets_view.py         # Gate ticket queue & detail
        verify_view.py          # Split-pane OCR image + SVG/QGraphics bbox overlay
        rules_view.py           # Rules viewer & approval
        clients_view.py         # Clients & service catalogue
        waivers_view.py         # History waivers & backfill review
        reports_view.py         # KPIs + CSV export
        settings_view.py        # Tesseract path, Drive OAuth, OpenRouter key/opt-in, updates
  tests/
    unit/                       # utils, state machines, pii_redactor, rules, history_stats, ocr
    golden/bill/                # pass/fail Excel fixtures + expected.yaml
    integration/                # Supabase contract/RLS tests (opt-in w/ test env)
    ui/                         # pytest-qt smoke & interaction tests
  documents/
```

## 3. Configuration & Secrets Boundary

### Bundled/Public Config (safe in `.env` or PyInstaller config)
| Variable | Purpose |
|---|---|
| `AUDITOR_ENV` | `dev`, `test`, `prod` |
| `SUPABASE_URL` | Supabase project HTTPS URL |
| `SUPABASE_ANON_KEY` | Public anon key (protected by RLS — **NOT** `service_role`) |
| `APP_TZ` | `Asia/Kathmandu` |
| `TESSERACT_PATH` | Optional override; defaults to bundled `tesseract\tesseract.exe` |
| `OCR_LANGS` | `eng+nep` |
| `OCR_MAX_PAGES` | `50` |
| `ATTACHMENT_MAX_MB` | `25` |
| `OPENROUTER_BASE_URL` | `https://openrouter.ai/api/v1` |
| `OPENROUTER_DEFAULT_MODEL` | Free `:free` model ID (user-editable) |
| `GITHUB_RELEASES_URL` | Optional update-check endpoint |

### Per-User Secrets (Windows Credential Manager via `keyring` — never in repo or `.exe`)
- Supabase `access_token` / `refresh_token`
- Optional Google Drive OAuth refresh token
- Optional user's own `openrouter_api_key`

### Automation-PC-Only Secrets (only on the single `n8n` PC — NEVER in `.exe`)
- `SUPABASE_SERVICE_ROLE_KEY`, IMAP/SMTP credentials, Google Service Account JSON key.

## 4. Supabase PostgreSQL Data Model & RLS

All timestamps `TIMESTAMPTZ` (UTC). Money `NUMERIC(18,2)`. Primary keys `UUID DEFAULT gen_random_uuid()`.

### 4.1 Core Identity & Clients
- **`profiles`** (1:1 with `auth.users`): `id (PK FK auth.users), email (unique lower), full_name, role ('junior'|'senior'|'manager'|'partner'|'admin'), can_approve_rules (bool), is_active (bool), google_email, last_seen_at, created_at, updated_at`.
- **`clients`**: `id, code (unique), legal_name, pan, vat_registered, vat_no, pan_required_on_invoice, invoice_series, payment_terms_days, risk_level ('low'|'medium'|'high'), default_senior_id, default_partner_id, is_active, notes, drive_folder_id, drive_inbox_ids (jsonb), drive_output_id, drive_approved_id, drive_archive_id`.
- **`client_members`**: `client_id, user_id, can_view_files (bool)` — mirrors Drive access team for Supabase RLS file/content scoping.
- **`client_services`**: `id, client_id, service_name, default_rate (numeric), unit, vat_applicable, tds_applicable, tds_category, is_active`.

### 4.2 Master & Daily Task Lists (NEW Core Feature)
- **`master_tasks`**:
  `id, code (unique, e.g. MT-0042), title, description, client_id (nullable for firm tasks), gate ('bill'|'vat'|'tds'|'ledger'|'bank'|'payroll'|'itr'|'mail'|'general'), priority ('low'|'medium'|'high'|'urgent'), recurrence ('none'|'daily'|'weekly'|'monthly'|'quarterly'|'annual'), due_rule (jsonb: e.g. day_of_month / day_of_week / bs_month_day), est_minutes, default_assignee_id (nullable), checklist (jsonb array), is_active (bool), created_by, created_at, updated_at`.
- **`daily_tasks`**:
  `id, task_code (unique, e.g. DT-2083-0905-0012), master_task_id (nullable FK), task_date_ad (date), task_date_bs (text), title, description, client_id (nullable), gate, priority, status ('Open'|'Assigned'|'Claimed'|'InProgress'|'WaitingReview'|'Done'|'Cancelled'), assigned_to (nullable FK profiles), assigned_by (nullable FK profiles), assignment_source ('none'|'admin'|'self_pick'), assigned_at (timestamptz), started_at, completed_at, due_at, ticket_id (nullable FK tickets), notes, created_by, created_at, updated_at`.
  - Unique index: `(master_task_id, task_date_ad) WHERE master_task_id IS NOT NULL` (prevents duplicate daily generation).
  - Realtime enabled on `daily_tasks` so every `.exe` sees claim/assignment updates live.
- **`task_comments`**:
  `id, daily_task_id, author_id, body, created_at`.

### 4.3 Quality Review Gate Tables
- **`tickets`**: `id, ticket_no (unique, QG-<BS_YEAR>-<0000>), gate, origin ('desktop'|'mail'|'drive'), client_id, submitter_id, daily_task_id (nullable), status, current_round, rule_set_version, opened_at, closed_at, assigned_senior_id`.
- **`rounds`**: `id, ticket_id, round_no, submitted_by, submission_hash, rule_set_version, result ('pending'|'passed'|'failed'), blockers, majors, minors, infos, checked_at` (unique `ticket_id, round_no`).
- **`submissions`**: `id, round_id (unique), gate, data (jsonb), source_file_id`.
- **`documents`**: `id, round_id, drive_file_id, drive_revision_id, drive_md5, sha256, filename, mime, size_bytes, pages, capture_type, source_changed`.
- **`ocr_pages`**: `id, document_id, page_no, pass_no, engine, langs, mean_conf, text, words (jsonb), rotation, deskew_deg`.
- **`extracted_fields`**: `id, round_id, document_id, field, value_raw, value_ocr, value_final, page_no, bbox (jsonb), method, ocr_conf, confidence, status, verified_by, verified_at`.
- **`findings`**: `id, round_id, rule_id, severity, message, fix_hint, location (jsonb), wiki_ref, status_vs_previous, details (jsonb)`.
- **`approvals`**: `id, ticket_id, step_no, required_role, approver_id, decision, comment, decided_at`.
- **`rule_sets`**: `id, gate, version, status ('draft'|'approved'|'retired'), git_commit, content_hash, approved_by, approved_at, effective_from_bs, effective_from_ad`.
- **`outputs`**: `id, round_id, type ('O1'..'O7'), drive_file_id, name, sha256, created_at`.
- **`layout_profiles`**: `id, client_id, name, gate, match (jsonb), fields (jsonb), version, created_by, approved_by`.
- **`counterparties`**, **`history_facts`**, **`exceptions`** (waivers): per `HISTORY_REFERENCE.md §3`.
- **`mail_messages`** (for optional `n8n` mail intake/threading), **`drive_sync_state`**, **`drive_access_log`**.

### 4.4 Immutable Admin Activity Log (`activity_log`)
`id, at (timestamptz), actor_id (nullable FK profiles), actor_name, action (text), entity_type (text), entity_id (text), client_id (nullable), summary (text — NO PAN/amounts/PII), before (jsonb), after (jsonb), app_version (text), correlation_id (text)`.
- **Trigger:** `BEFORE UPDATE OR DELETE ON activity_log` raises exception `'activity_log is append-only'`.
- **RLS:** `SELECT` allowed for `admin` (and `manager` if enabled); `INSERT` via authenticated RPC / triggers only; `UPDATE`/`DELETE` denied for all roles.
- **Realtime enabled** so Admin Activity Monitor updates live.

### 4.5 Mandatory Atomic PostgreSQL RPCs (`supabase/migrations/0002_rls_and_rpcs.sql`)
1. `generate_daily_tasks(p_date_ad date, p_date_bs text)` — admin/manager (or `n8n` service_role); creates `Open` or pre-assigned tasks from active `master_tasks` idempotently.
2. `claim_task(p_task_id uuid)` — any active staff; runs `UPDATE daily_tasks SET assigned_to = auth.uid(), assigned_by = auth.uid(), assignment_source = 'self_pick', status = 'Claimed', assigned_at = now() WHERE id = p_task_id AND status = 'Open' AND assigned_to IS NULL RETURNING *`. Raises conflict error with current owner name if already taken. Logs `task.claimed`.
3. `assign_task(p_task_id uuid, p_assignee uuid, p_reason text)` — admin/manager; assigns or reassigns atomically. Logs `task.assigned` / `task.reassigned`.
4. `release_task(p_task_id uuid, p_reason text)` — assignee (if `Claimed`/`InProgress`) or admin/manager; returns task to `Open`. Logs `task.released`.
5. `transition_daily_task(p_task_id uuid, p_to_status text, p_note text)` — validates allowed edge & ownership; logs `task.status_changed`.
6. `next_ticket_no(p_bs_year int)` — atomic per-BS-year sequence returning `QG-<YEAR>-<0000>`.
7. `transition_ticket(p_ticket_id uuid, p_to_status text, p_reason text)` — validates edge, writes `activity_log`.
8. `approve_ticket(p_ticket_id uuid, p_comment text)` — checks role, `submitter != auth.uid()`, no duplicate approver, and client access; on final approval transitions to `Approved`. A later senior `release_ticket` call writes trusted bill history when it transitions the ticket to `Released`.
9. `waive_finding(p_finding_id uuid, p_reason text, p_expires_at timestamptz)` — senior+; rejects arithmetic/identity/exact-duplicate Blockers; writes `exceptions` + `activity_log`.

### 4.6 Key RLS Policies Summary
- **`daily_tasks`:** `SELECT` allowed to **all active authenticated staff** (so everyone sees `assigned_to_name` / `Picked by` and never duplicates work). Direct `UPDATE` restricted — all mutations go through the atomic RPCs above!
- **`master_tasks`:** `SELECT` for `senior`/`manager`/`partner`/`admin` (and assigned tasks); `INSERT`/`UPDATE` for `admin`/`manager`.
- **`activity_log`:** `SELECT` for `admin` (and read-only for `manager` if approved); never `UPDATE`/`DELETE`.
- **`clients`, `tickets`, `rounds`, `findings`, `documents`, `history_facts`:** Scoped by role + `client_members` (so confidential client documents/amounts aren't exposed outside authorized team members).
- **`users/profiles`:** Disabled (`is_active = false`) accounts fail a shared SQL helper `is_active_staff()` checked on **every** RLS policy.

## 5. OpenRouter Free AI Advisor Contract (`services/ai_advisor.py`)

`AdvisoryRequest` carries a task (`summarize_findings`, `draft_reply`, or `suggest_gate`), bounded prompt text, redaction terms, and an allow-listed free model. `AdvisoryResponse` always declares `advisory_only=True` and returns either text or a safe error.

- The personal key, model choice, and explicit opt-in are stored in the current Windows profile through `keyring` (`auditro_openrouter`). A request is rejected unless both the key and opt-in are present.
- Ticket Review sends only rule IDs and severities. The local redactor also covers PANs, bank account numbers, emails, phones, amounts, invoice IDs, and caller-supplied client names.
- Uses a 15-second timeout and returns inline errors for `429`, timeout, and connection failures. It never blocks rule checks, ticket submission, or approval actions.
- The UI labels output **`AI Advisory (Info — verify manually)`** and shows it as copyable plain text. Advice never changes a finding or ticket state.

## 6. PyInstaller Packaging & Inno Setup Build

1. Build command (Windows PowerShell, native — no Docker):
   ```powershell
   uv run pyinstaller auditro.spec --clean --noconfirm
   ```
2. `auditro.spec` uses **`onedir`** mode:
   - Includes `rules/`, `templates_xlsx/`, UI icons/QSS, and (optionally) `tesseract/` binary + `tessdata/` (`eng.traineddata`, `nep.traineddata`).
   - Excludes `.env` secrets, `tests/`, dev tools.
3. Wrap `dist/Auditro/` into `AuditroSetup-<version>.exe` using **Inno Setup (`installer/auditro.iss`)**:
   - Installs to `%LOCALAPPDATA%\Programs\Auditro` (no admin rights needed on staff laptops!).
   - Creates Start Menu & Desktop shortcuts.
   - Stores runtime logs & working copies in `%LOCALAPPDATA%\Auditro\` (never next to `.exe`).

## 7. Security Requirements

- **No `service_role` key, DB password, SA key, or mail password in `.exe` or git.**
- Supabase RLS active (`ALTER TABLE ... ENABLE ROW LEVEL SECURITY`) on **every** table in `public`.
- `eval`, `exec`, `pickle`, `yaml.load` strictly forbidden.
- Macros (`.xlsm`), executables, encrypted archives, and decompression bombs rejected before parsing.
- Optional local Windows Defender scan (`MpCmdRun.exe -Scan -ScanType 3 -File <path>`) when running on Windows.
- Logs redact PAN, names, amounts, secrets, and raw document text.
- `bandit` and `pip-audit` run on every PR / release.

## 8. Testing Strategy

| Level | Scope | Tool |
|---|---|---|
| Unit | `money`, `dates_bs`, `words_np`, `state_machine`, `task_state_machine`, `pii_redactor`, `rules` checks, `history_stats`, `ocr_preprocess` | `pytest`, `hypothesis` |
| Rule golden | Every rule pass + fail fixture + full regression pack | `pytest tests/golden/` |
| UI (headless) | PySide6 login, Master/Daily board, Claim lock feedback, Verification overlay, Check File | `pytest-qt` (`QT_QPA_PLATFORM=offscreen`) |
| Supabase RLS & RPC | Concurrent `claim_task`, disabled user block, append-only `activity_log`, atomic `approve_ticket` | `pytest tests/integration/` (against test Supabase project) |
| Packaging smoke | Build `dist/Auditro/auditro.exe` & launch smoke check on clean Windows profile | PowerShell release script |

Coverage gates: **≥90%** on `rules/`, `core/state_machine.py`, `core/task_state_machine.py`, `utils/`; **≥80%** overall on `core/` + `services/`.

## 9. M14 Data and Runtime Contracts

The Drive intake table and authorization contracts are implemented locally in migrations `0010` and `0011`. The headless worker and its server-only result/retry RPC are implemented in `src/auditro/worker/` and migration `0012`. M14-T4 adds Gmail metadata binding and a leased reply outbox in migration `0013`. Desktop migration `0019` adds private source/OCR evidence, `0027` persists source-backed Unrouted tickets for routing, and `0028` records Drive access events through a protected RPC. Check File stores source and pinned Drive metadata, OCR evidence, extracted fields, submission, and findings; Ticket Review can reopen sources, verify fields, append a deterministic recheck round, and compare current Drive revision/MD5. GateOutput upload creates new files under the selected client's folder. Live Supabase RLS, storage policies, SQL execution, Google Drive access, Gmail delivery, approval concurrency, and Windows supervision still need owner-project validation. PDF/A conformance remains open under M13-T1.

M12-T10 migration `0020` seeds the server-side copy of `rules/approval_matrix.yaml`, creates an ordered approval plan for each passing ticket round, and resolves bill amount/client risk before approval. The `approve_ticket` RPC locks the ticket and next step, requires the exact next role, rejects the submitter and any repeated person, logs each step, and moves to `Approved` only after no pending steps remain. A senior `release_ticket` action is the final step before history is trusted. Ticket Review reads the plan through ticket-scoped RLS. The migration and local UI/service behavior are not owner-project validated yet.

Migration `0021` appends ticket status and round transitions; reports use completed event pairs for average time by status, alongside current-state age. `0022` publishes small ID-only changes for `daily_tasks`, `activity_log`, and `tickets`. `RealtimeService` uses the async client on a background asyncio loop because the synchronous client does not implement channel subscriptions. Realtime events only request normal authenticated REST refreshes and do not carry task, client, or ticket details to the UI. Project publication, authorization, reconnect, and event delivery checks remain owner-run.

### 9.1 Drive Link Intake and Gate Worker

The RLS-protected `intake_requests` table stores: `id`, `channel` (`app`/`email`), unique `request_key`, unique email `message_id` when present, `actor_id`, verified sender email, requested gate/client code and resolved client ID, canonical Drive file ID, revision/checksum metadata, status, claim token/lease, attempts, safe error code, reply text, resulting ticket/round IDs, and timestamps. Never store raw file bytes, OAuth tokens, or unredacted email bodies in this row.

Atomic `create_intake_request` and worker claim/completion RPCs use row locks, leases, attempt limits, and idempotency checks. App inserts use the signed-in JWT. The automation-PC worker uses its server credential; n8n uses the same PC-only credential only for the narrow email-intake, mail-binding, and reply-outbox RPCs. RLS allows staff to view only their own authorized request, while server-role access is limited to those automation processes on the single PC.


The local worker lives in `src/auditro/worker/` and uses `GateWorkerSettings`, a keyring-backed Supabase worker credential, a Google service-account token provider, `WorkerIntakeRepository`, and the existing `DriveService`/`TicketService`. It downloads a Drive object only after active-profile, authenticated-company-email, client-membership, requested-code, and Drive-parent checks. It pins the source revision and MD5, verifies the downloaded bytes, calls the same `TicketService`/pure rule engine, stages private source/OCR evidence against its live lease, and persists a ticket or new round plus safe reply text through the server-only atomic RPC. Migration `0024` attaches evidence in the transaction and clears staging on completion or retry. The worker retries bounded transient failures under a lease. A pass sets `ReadyForApproval` and never approves the ticket. n8n must not use Execute Command and must not decide a gate result. Multi-format local bill checks and desktop/worker source evidence code exist; live validation remains open.

The M14-T4 Gmail path is defined in `n8n/mail_intake.json` and `n8n/threaded_reply.json`. The first workflow reads full Gmail messages, validates company-domain and Google Authentication-Results signals, and calls only `create_intake_request` and `bind_intake_mail_metadata`. The second claims one result using `claim_intake_reply`, replies to the stored Gmail thread, then calls `complete_intake_reply`. Migration `0013` stores immutable Gmail IDs and the leased reply outbox. The workflow body includes a stable request reference; after a send/database interruption, the next claim checks the thread for that marker and records the existing Gmail reply. Both workflows disable n8n execution-data saves and remain inactive until credentials and a dedicated mailbox/project are tested. Unauthenticated senders get no reply to prevent backscatter. Gmail auth-header trust and actual delivery remain owner-run validation items.

`BatchCheckService` and the Batch Check view apply the existing `TicketService` independently to up to 50 files, report progress and per-file failures, and mark repeated SHA-256 values or client/invoice pairs before staff submit. Each file check loads the selected client's released-history context through the same access-checked RPC as Check File. Live RPC, RLS, and submission validation remain pending owner project access.

M13-T5 Reports applies the selected AD date range, client, and staff to task, ticket, finding, and timer queries. The report shows task completion, overdue tasks, unstarted open tasks, gate first-pass rate, average rounds, failed rules, completed time per ticket status, current ticket-state age, and logged timer minutes against Master Task estimates. Migration `0021` appends status/round transitions; current-state age uses `tickets.updated_at`, and historical duration averages start from each post-migration transition or an existing-ticket baseline snapshot. CSV export serializes the exact loaded report summary and scope.

M12-T7/M13-T10 use the same authenticated ticket evidence RPC for initial submissions and later rounds. Private Storage paths include client and uploader UUID folders; Storage policies require active client access. The database function rechecks the path, client/gate identity, JSON shapes, final ticket status, and source size before inserting one round, document, submission, OCR pages, extracted fields, findings, and activity entry atomically. Previous rounds are retained. Owner-project policy and transaction validation remains required before production use.

M14-T1 through M14-T4 and M14-T11 have local source definitions and local tests. Migrations `0010` through `0014`, RLS, realtime, Google Drive behavior, Gmail threading, credential assignment, task-comment authorization, and Windows automation supervision have not been verified against the owner project yet.

### 9.2 Workspace Records and RPCs

| Proposed data | Purpose and constraints |
|---|---|
| `compliance_obligations` | Client, gate, BS period, Gregorian due date, configured schedule version, status, owner and linked task/ticket. Display due dates in BS; schedules use firm-approved values only. |
| `client_document_requests` | Requested document kind, client/period, owner, Gregorian due date, status, safe reminder draft, received document/ticket reference and activity audit. Display due dates in BS where shown to staff. |
| `batch_runs`, `batch_items` | Batch owner, up to 50 file records, file hash, per-file status/result and duplicate references. Do not submit duplicate items. |
| `task_time_entries` | Daily task, user, UTC start/stop, paused state and adjustment audit; enforce one active timer per user. |
| `task_comments` | Existing table; M14-T11 adds typed repository/service/UI use, assignee/manager RLS, and a server-only append RPC with body-free activity summaries. |
| `compliance_deadlines` | M14-T7 migration `0015` stores manually approved client/obligation/BS-period dates, owner, linked task/ticket, state, and completion reason. Direct writes are blocked; create and completion use audited RPCs. |
| `client_document_requests` | M14-T8 migration `0016` stores client/document/period/request/due/owner/status, reminder draft and optional task/ticket links. Direct writes are blocked; create and lifecycle changes use audited RPCs. |
| `task_time_entries` | M14-T14 migration `0017` stores UTC timer sessions, enforces one running/paused timer per user, and exposes start/pause/resume/stop through audited RPCs. Direct writes are blocked; RLS limits reads to the user and manager roles. |
| Leave handover | M14-T15 migration `0018` locks every non-final task assigned to the absent staff member, validates the full per-task replacement map before writes, then reassigns and logs each task in one transaction. |
| Ticket sources and OCR evidence | M12-T7/M13-T10 migration `0019` stores private source paths and Drive revision metadata, links OCR pages/images and extracted fields to each round, and appends corrected checks through a locked same-ticket RPC. |
| Approval plans | M12-T10 migration `0020` stores the active server-owned matrix, persists ordered steps per passing round, and approves only after each required role acts through the locked RPC. |
| Ticket state history | M12-T8/M13-T5 migration `0021` appends ticket status and round transitions. Reports calculate completed state durations; old tickets start from a current-state baseline snapshot. |
| Realtime publication | M12-T8 migration `0022` publishes Daily Tasks, Activity Monitor, and Ticket IDs. The desktop uses the async Realtime client on a worker thread and refetches authorized rows through normal RLS. |
| Gate task linkage | M13-T11 migration `0023` adds a row-locked task-linked submission RPC, one-to-one ticket/task links, ticket-driven review state updates, and a database completion guard. General task completion requires a note; gate task completion requires the linked ticket to be `Released`. |
| Worker source and OCR evidence | M14-T3 migration `0024` lets the service-role worker stage a private Drive source plus page/field evidence against its active request lease. Triggers attach that evidence during the existing atomic intake submission transaction and clear staging on completion/retry. |
| Admin staff access | M13-T12 migration `0025` restricts profile and membership writes to audited Admin RPCs, protects the last active Admin, and requires open-task handover before deactivation. A server-side Edge Function invites company-domain staff with the service-role secret held in Supabase Functions. |
| Released bill history | M13-T2 migration `0026` records invoice and item-rate facts on the approved-to-Released transition, backfills released tickets idempotently, and exposes approved invoices, item rates, verified counterparties, and active waivers through a client-access-checked RPC used before desktop bill checks. |
| Persisted Unrouted tickets | M13-T1 migration `0027` stores source-backed ambiguous submissions with OCR evidence and lets authorized staff route them to the selected client and enabled `bill` gate. |
| Drive access audit | M13-T3 migration `0028` revokes direct `drive_access_log` table access and appends Drive check/download/upload/revision events through an active-staff RPC, with body-free activity summaries and client/ticket authorization checks. |

Add a row-locking bulk handover RPC that previews/validates eligible assignments, applies all selected replacements atomically, and logs a reason and each changed task. Ticket round creation must use the same ticket ID and refuse final tickets. Notifications and `Ctrl+K` search are RLS-filtered views over existing tables, not privileged bypasses.

The Ctrl+K search adapter uses the signed-in Supabase client and queries RLS-visible client, ticket, and saved submission records. Search text, including PAN, must not enter logs. Invoice search depends on persisted `submissions.data.header.invoice_no`; owner-project PostgREST and RLS checks remain required.

### 9.3 Desktop and Test Boundaries

- Add UI-owned tray, global search, watch-folder, compliance calendar, document request, batch, timer, and handover screens/adapters under `src/auditro/ui/`. M14-T11 adds the Daily Task comments dialog and assignee/manager access checks. `QFileSystemWatcher` events are debounced and dispatched to `QThreadPool`; arrival never submits a ticket.
- Add service/repository DTO contracts before widgets. No UI code queries Supabase directly. Search by PAN is permitted only through existing client RLS and query text is excluded from logs.
- Tests must cover email and app idempotency, forged/unknown senders, inactive users, wrong client folder/code, denied Drive access, unsupported files, duplicate rounds, NeedsVerification, approval separation, batch duplicates and partial failures, handover rollback, timer concurrency, and regressions for current tasks/tickets/approvals/history.
- Live mail authentication, Drive ACL, Supabase RLS/Realtime, and clean automation-PC operation remain unverified until owner credentials and environment are supplied.
