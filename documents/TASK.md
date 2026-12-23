# TASK.md — Auditro Desktop `.exe` Implementation Plan

> **Purpose:** Single source of truth for building **Auditro (`v0.3`)** — a Windows Desktop `.exe` application combining **Master & Daily Task Management** (with Admin activity visibility and exclusive task locking), the **Quality Review Gate** (`#bill` first, then `#vat`..`#mail`), **Local Tesseract 5 OCR**, **Supabase (PostgreSQL + Auth + RLS + Realtime)**, optional single-PC **`n8n`**, and optional **OpenRouter free AI** (advisory-only, PII-redacted).
>
> **Canonical Sources:** [README.md](README.md), [PRD.md](PRD.md), [ARCHITECTURE.md](ARCHITECTURE.md), [TRD.md](TRD.md), [RULES.md](RULES.md), [OCR_PIPELINE.md](OCR_PIPELINE.md), [DRIVE_INTEGRATION.md](DRIVE_INTEGRATION.md), [HISTORY_REFERENCE.md](HISTORY_REFERENCE.md), [OPERATIONS.md](OPERATIONS.md), [CONVENTIONS.md](CONVENTIONS.md), [GITHUB.md](GITHUB.md).

---

## 1. Execution Rules & Non-Negotiables

1. **Work milestone by milestone (`M0` → `M14`), one Task ID at a time.** Never start a dependent milestone until the current milestone meets its **"Done When"** gate ([CONVENTIONS.md §7](CONVENTIONS.md)). M11 and M14 live Supabase checks wait for the owner-provided project configuration; source work that does not need that access may continue. The owner approved M14 Phase 1; implementation is underway with `#bill` first.
2. **Hard Technology Constraints (v0.3):**
   - **Windows Desktop `.exe`:** Python 3.12 (`uv`) + **PySide6 (Qt 6)** + **PyInstaller (`--onedir`)** + **Inno Setup**.
   - **No Docker, no SQLite, no Redis, no Celery, no Ollama, no Flask/Jinja2/HTMX/Next.js.**
   - **Database & Realtime:** **Supabase** (`supabase-py`, PostgreSQL + Auth + RLS + Realtime).
   - **Optional 24/7 Automation:** Free self-hosted **`n8n`** (`npm install -g n8n`) on **one** always-on PC only.
   - **Optional Free AI:** **OpenRouter `:free` models** via per-user API key in Windows Credential Manager (`keyring`), **strictly advisory-only (`Info`/drafts)** and **PII-redacted before sending**.
   - **Drive Link Gate:** App and email intake share one Python service/rule path; n8n never runs rule logic or Execute Command.
3. **Secret Safety in `.exe`:**
   - Staff `.exe` holds **ONLY** `SUPABASE_URL` and `SUPABASE_ANON_KEY`.
   - **Never** embed `SUPABASE_SERVICE_ROLE_KEY`, raw Postgres password, Google Service Account JSON, or mailbox passwords in code, `.spec`, or installers.
4. **Core Invariants ([CONVENTIONS.md §1](CONVENTIONS.md)):**
   - Money is `Decimal` (`NUMERIC(18,2)`), never `float`.
   - No `eval`, `exec`, `pickle`, or `yaml.load` (`yaml.safe_load` + Pydantic v2 only).
   - `rules/`, `core/`, and `utils/` have **zero** PySide6 or Supabase imports.
   - All mutations to `daily_tasks` and `tickets` go through atomic Supabase RPCs (`claim_task`, `assign_task`, `approve_ticket`, etc.) and write to append-only `activity_log`.
   - No PII, PAN, amounts, or file contents in local logs (`%LOCALAPPDATA%\Auditro\logs\`).
   - Follow [GITHUB.md](GITHUB.md) (`type(scope): imperative summary`, stage specific files only).

---

## 2. Strict File & Module Ownership Matrix (Zero-Conflict Boundary)

Whether Core/Backend tasks are built in ChatGPT and UI tasks in Antigravity (or both here), **every Task ID has one clear owner**:

| Path / Layer | Owner | Rules to Prevent Conflicts |
|---|---|---|
| `pyproject.toml`, `uv.lock`, `.env.example`, `auditro.spec`, `installer/auditro.iss`, `.github/workflows/*` | **Core / Packaging** | Packaging, dependencies, and CI only. |
| `supabase/migrations/**`, `supabase/seed_dev.sql` | **Core / DB** | All tables, triggers, RLS policies, and atomic RPCs. |
| `src/auditro/core/**`, `utils/**`, `rules/**`, `pipeline/**`, `data/**`, `services/**` | **Core / Services** | **Zero PySide6 imports.** Exposes frozen typed DTOs (`data/dtos.py`) and service classes (`services/`). |
| `rules/**`, `templates_xlsx/**`, `n8n/**` | **Core / Automation** | YAML rules, Excel templates, and exported n8n workflow JSONs. |
| `src/auditro/main.py`, `src/auditro/ui/**` | **Desktop UI (PySide6)** | **Only place importing PySide6.** Calls `services/` via `ui/workers.py` (`QThreadPool`) using frozen DTOs (§3). Never issues raw Supabase queries inside widgets. |
| `tests/unit/**`, `tests/golden/**`, `tests/integration/**` | **Core / Services** | Domain, rule golden, `hypothesis`, and Supabase RPC/RLS tests. |
| `tests/ui/**` | **Desktop UI (PySide6)** | `pytest-qt` (`QT_QPA_PLATFORM=offscreen`) widget and worker tests. |

---

## 3. Shared Contracts (Frozen Interface Between `services/` and `ui/`)

### 3.1 Threading & Error Contract
- Every `services/` call that performs network, DB, OCR, or file I/O runs inside `QRunnable` (`src/auditro/ui/workers.py`) and returns a typed DTO or raises a `GateError` subclass (`core/exceptions.py`), which the worker emits via `error(code: str, message: str, correlation_id: str)` signal to display in a non-blocking banner/toast.
- Services format money as `str` (`"1560.00"` via `utils/money.py`) or `Decimal`, and dates as UTC `datetime` + helper strings (`format_ktm`, `format_bs`).

### 3.2 Frozen Service Methods & DTOs (`src/auditro/data/dtos.py` + `src/auditro/services/`)

| Service | Key Methods | Returned DTOs / Behavior |
|---|---|---|
| `AuthService` | `sign_in(email, password)`, `sign_in_google_oauth()`, `restore_session()`, `sign_out()`, `current_profile()` | `UserProfileDTO(id, email, full_name, role, can_approve_rules, is_active)` + `keyring` token storage. |
| `ActivityService` | `list_activity(actor_id?, action?, entity_type?, date_from?, date_to?, limit=100)`, `subscribe_live(callback)` | `list[ActivityItemDTO(id, at, actor_name, action, entity_type, entity_id, client_code, summary)]` (`admin`/`manager`). |
| `TaskService` | `list_master_tasks(...)`, `create_master_task(...)`, `update_master_task(...)`, `generate_daily_tasks(date_ad)`, `list_daily_tasks(date_ad, filter_scope?)`, `claim_task(task_id)`, `assign_task(task_id, assignee_id, reason)`, `release_task(task_id, reason)`, `transition_daily_task(task_id, to_status, note)`, `subscribe_daily_tasks(callback)` | `MasterTaskDTO`, `DailyTaskDTO(id, task_code, title, client_id, client_code, gate, priority, status, assigned_to, assigned_to_name, assignment_source, due_at, ticket_id)`. `claim_task` raises `TaskAlreadyClaimedError` if claimed concurrently. |
| `ClientService` | `list_clients(active?, q?)`, `create_client(...)`, `update_client(...)`, `list_services(client_id)`, `upsert_service(...)` | `ClientDTO`, `ClientServiceDTO`. |
| `TicketService` | `check_local_file(file_path, client_id, gate?)`, `submit_or_resubmit(...)`, `list_tickets(...)`, `get_ticket_detail(ticket_ref, round_no?)`, `route_unrouted(ticket_id, gate, client_id)` | `TicketSummaryDTO`, `TicketDetailDTO(ticket, client, rounds, findings, documents, outputs, approvals, ocr_edits)`. |
| `VerificationService` | `get_verification_items(ticket_id)`, `submit_verifications(ticket_id, corrections)` | `VerificationFieldDTO(id, field, label, value_ocr, value_final, page_no, bbox, ocr_conf, confidence, status)`. |
| `ApprovalService` | `approve_ticket(ticket_id, comment?)`, `return_ticket(ticket_id, comment)`, `release_ticket(ticket_id)`, `waive_finding(finding_id, reason, expires_at?)`, `list_waivers(client_id?)` | `ApprovalResultDTO`, `WaiverDTO`. |
| `RuleService` | `list_rule_sets(gate)`, `dry_run(file_path, gate, client_id)`, `approve_version(gate, version, effective_from_bs)` | `RuleSetSummaryDTO`, `FindingDTO`. |
| `ReportService` | `get_summary(filters)`, `export_csv(filters, out_path)` | `ReportSummaryDTO(task_completion_by_staff, first_pass_rate, avg_rounds, top_failed_rules, time_in_state)`. |
| `AIAdvisorService` | `advise(AdvisoryRequest)` (reads user key from `keyring`, runs `pii_redactor.redact()`) | `AdvisoryResponse(ok, advisory_only=True, text, model, error)`. |

### 3.3 PySide6 Desktop Screens (`src/auditro/ui/views/`)

| # | Screen | Allowed Roles | Key UI Responsibilities |
|---|---|---|---|
| 1 | `LoginView` | Public | Supabase Auth email/password + Google OAuth button; restores session from `keyring`; shows connection status. |
| 2 | `DailyTasksView` | All active | **Today’s dated work:** Date picker (AD + BS), tabs (`All Today`, `Open Pool`, `My Tasks`, `Picked/Assigned`, `Done`), live Realtime updates, **Pick Task** button on Open rows, **owner badge (`Picked by: <Name>` / `Assigned to: <Name>`) visible to everyone**, Admin **Assign / Reassign / Release** + **Generate Today's Tasks** button, **Open in Gate Checker** link. |
| 3 | `MasterTasksView` | `admin`, `manager`, `senior` (view) | Firm-wide catalogue of all task templates (`MT-XXXX`), with client, gate, recurrence, priority, default assignee, and active/paused state. |
| 4 | `ActivityView` | `admin` (`manager` read) | **Admin Activity Monitor:** Live chronological feed of all staff actions (tasks, tickets, OCR edits, waivers, approvals), filters (staff, action, date), CSV export. |
| 5 | `CheckFileView` | All active | Drag-and-drop Excel/PDF/image/Word file, select Client + Gate (or Auto-classify), run local `#bill` rules instantly, view severity-ranked findings, export `O2`–`O6` PDF/XLSX, optional **AI Advisory** drawer (`Info` only). |
| 6 | `TicketsView` | All (role/ACL scoped) | Ticket queue + Ticket Detail (round tabs, round diff `new`/`still_open`/`resolved`, findings, Senior "Edits since OCR", Approve/Return/Waive/Release controls, `O2`–`O6` export & Drive links). |
| 7 | `VerifyView` | Submitter, `senior+` | Split-pane `QGraphicsView` page viewer (zoom/pan + color-coded `[x1,y1,x2,y2]` boxes) + right-hand editable fields + "Save as layout profile". |
| 8 | `RulesView` | `senior+` | Rule versions table, Dry Run tester, Rule Approver activation (`can_approve_rules`). |
| 9 | `ClientsView` | `senior+` | Client master CRUD + inline Service Catalogue (`client_services`) + `client_members` team access. |
| 10 | `WaiversView` | `senior+` | Active/expired waivers audit table + legacy Drive backfill confirmation checklist. |
| 11 | `ReportsView` | `manager+` | Staff task completion, gate first-pass rate, avg rounds, most-failed rules, time-in-state, CSV export. |
| 12 | `SettingsView` | All | Local Tesseract path check, Google Drive OAuth link/unlink, **Optional OpenRouter Free Key (`keyring`) + Model + Opt-in toggle**, app version & update check. |

---

## 4. Milestone-by-Milestone & Task-by-Task Plan

### Milestone 0 — Desktop Skeleton, Pure Utilities & Packaging Smoke (`M0`)
> **Goal:** Python 3.12 (`uv`), PySide6 shell, `Settings` + `keyring`, `core/` primitives, CI, and PyInstaller `--onedir` smoke build (`auditro.exe`) launches cleanly.

- [x] **M0-T1: Repository, `uv` Tooling, Pure Core & Utilities**
  - **Owner:** Core / Services
  - **Files:** `pyproject.toml`, `uv.lock`, `.env.example`, `.pre-commit-config.yaml`, `.github/workflows/ci.yml`, `src/auditro/core/{config.py,exceptions.py,logging.py,pii_redactor.py}`, `src/auditro/utils/{money.py,dates_bs.py,hashing.py}`, `tests/unit/test_m0_core.py`
  - **Details:**
    - Configure `uv` (Python 3.12), `PySide6`, `supabase`, `keyring`, `pydantic>=2`, `pyyaml`, `openpyxl`, `nepali-datetime`, `rapidfuzz`, `reportlab`, `pypdf`, `structlog`, `ruff`, `mypy --strict`, `pytest`, `pytest-qt`, `hypothesis`, `bandit`, `pip-audit`, `pyinstaller`.
    - `Settings`: `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `APP_TZ`, `TESSERACT_PATH`, `OCR_LANGS`, `OPENROUTER_BASE_URL`, etc. (zero Docker/Redis/SQLite/Ollama).
    - `money.py` (`Decimal` only, half-up), `dates_bs.py` (BS ↔ AD, `format_ktm`, `format_bs`), `pii_redactor.py` (strips 9-digit PANs, emails, phone numbers, amounts), `logging.py` (rotating JSON log in `%LOCALAPPDATA%\Auditro\logs\`, PII-redacted).
    - Native Windows/Ubuntu CI running `ruff`, `mypy --strict`, `pytest` (`QT_QPA_PLATFORM=offscreen`), `bandit`, `pip-audit`.
  - **Done When:** `ruff`, `mypy --strict`, `pytest`, and `bandit` pass with `hypothesis` tests for `money`, `dates_bs`, and `pii_redactor`.
  - **Commit:** `build: scaffold auditro desktop package, pure utils, and ci`

- [x] **M0-T2: PySide6 App Shell, Async Worker Bridge & PyInstaller Smoke Build**
  - **Owner:** Desktop UI (PySide6) + Packaging
  - **Depends On:** `M0-T1`
  - **Files:** `src/auditro/main.py`, `src/auditro/ui/{app_window.py,theme.py,workers.py}`, `auditro.spec`, `tests/ui/test_m0_shell.py`
  - **Details:**
    - `MainWindow` with role-aware navigation sidebar, status bar (Supabase connection indicator + current BS/AD date), and toast/banner error slot.
    - `workers.py`: reusable `TaskWorker(QRunnable)` executing services off the GUI thread.
    - `auditro.spec` (`--onedir`, windowed, excludes `.env`/secrets/tests).
  - **Done When:** `pytest tests/ui/test_m0_shell.py` passes offscreen AND `uv run pyinstaller auditro.spec --clean --noconfirm` builds `dist/Auditro/auditro.exe` cleanly.
  - **Commit:** `feat(ui): add PySide6 main shell, async worker bridge, and pyinstaller spec`

---

### Milestone 1 — Supabase Schema, RLS, Auth & Admin Activity Monitor (`M1`)
> **Goal:** Staff sign in safely via `anon` key + RLS; disabled users blocked; immutable `activity_log` captures actions and displays live in Admin Activity Monitor.

- [x] **M1-T1: Supabase SQL Schema, Immutable `activity_log` Trigger, RLS & Core RPCs**
  - **Owner:** Core / DB
  - **Depends On:** `M0-T1`
  - **Files:** `supabase/migrations/0001_core_schema.sql`, `supabase/migrations/0002_rls_and_rpcs.sql`, `supabase/seed_dev.sql`
  - **Details:**
    - Create all v0.3 tables (`profiles`, `clients`, `client_members`, `client_services`, `master_tasks`, `daily_tasks`, `task_comments`, `tickets`, `ticket_sequences`, `rounds`, `submissions`, `documents`, `ocr_pages`, `extracted_fields`, `findings`, `approvals`, `rule_sets`, `outputs`, `layout_profiles`, `counterparties`, `history_facts`, `exceptions`, `mail_messages`, `drive_sync_state`, `drive_access_log`, `activity_log`).
    - Enable RLS on every table; `is_active_staff()` guard on all policies; append-only trigger on `activity_log` (`BEFORE UPDATE OR DELETE`).
    - Enable Supabase Realtime publication on `daily_tasks` and `activity_log`.
    - Implement atomic RPCs (`generate_daily_tasks`, `claim_task`, `assign_task`, `release_task`, `transition_daily_task`, `next_ticket_no`, `transition_ticket`, `approve_ticket`, `waive_finding`).
  - **Done When:** SQL migrations apply cleanly to a Supabase project; RLS & RPC checks verified.
  - **Commit:** `feat(db): add Supabase v0.3 schema, RLS policies, and atomic RPCs`

- [x] **M1-T2: Supabase Client, `keyring` AuthStore, DTOs & `AuthService` / `ActivityService`**
  - **Owner:** Core / Services
  - **Depends On:** `M0-T1`, `M1-T1`
  - **Files:** `src/auditro/data/{client.py,auth_store.py,dtos.py,realtime.py}`, `src/auditro/data/repositories/{auth_repo.py,activity_repo.py}`, `src/auditro/services/{auth_service.py,activity_service.py}`, `tests/unit/test_auth_and_activity.py`
  - **Details:**
    - `SupabaseGateway` using `SUPABASE_URL` + `SUPABASE_ANON_KEY` + user JWT; refreshes tokens via Windows Credential Manager (`keyring`).
    - `ActivityService`: queries `activity_log` with filters + CSV export + Realtime subscription callback.
  - **Done When:** Unit tests pass (mocked Supabase client) and integration tests pass when `AUDITOR_TEST_SUPABASE_URL` is configured.
  - **Commit:** `feat(auth): add Supabase auth client, keyring store, and activity service`

- [x] **M1-T3: Login Window & Admin Activity Monitor UI**
  - **Owner:** Desktop UI (PySide6)
  - **Depends On:** `M0-T2`, `M1-T2`
  - **Files:** `src/auditro/ui/views/{login_view.py,activity_view.py}`, wire into `app_window.py`, `tests/ui/test_m1_auth_activity.py`
  - **Details:**
    - `LoginView`: Email/password + Google OAuth PKCE launch, auto-restore session, clear inactive-account error.
    - `ActivityView` (`admin`/`manager` only): Live table (`Time KTM`, `Staff`, `Action`, `Entity`, `Client`, `Summary`), filters, CSV export, Realtime auto-refresh.
  - **Done When:** `pytest-qt` tests verify login flow, role-gated Activity Monitor visibility, and table filtering.
  - **Commit:** `feat(ui): add login screen and live Admin Activity Monitor`

---

### Milestone 2 — Master Task List, Daily Task Board & Exclusive Claiming (`M2`)
> **Goal:** Admin manages Master Tasks and generates/assigns Daily Tasks; staff pick open tasks atomically; every staff member immediately sees who owns each task.

- [x] **M2-T1: Task State Machine, Task Repository & `TaskService`**
  - **Owner:** Core / Services
  - **Depends On:** `M1-T2`
  - **Files:** `src/auditro/core/task_state_machine.py`, `src/auditro/data/repositories/task_repo.py`, `src/auditro/services/task_service.py`, `tests/unit/test_task_state_machine.py`
  - **Details:**
    - Declarative transition table (`Open`, `Assigned`, `Claimed`, `InProgress`, `WaitingReview`, `Done`, `Cancelled`) with guards (`release`/`reassign`/`cancel` require reason).
    - `TaskService` wrapping `generate_daily_tasks`, `claim_task` (maps conflict to `TaskAlreadyClaimedError` with owner name), `assign_task`, `release_task`, `transition_daily_task`, and Realtime listener.
  - **Done When:** 100% of allowed and forbidden task transitions pass unit tests (≥90% coverage on `task_state_machine.py`); concurrent `claim_task` conflict handling tested.
  - **Commit:** `feat(tasks): add Master/Daily task state machine and atomic claim service`

- [x] **M2-T2: Master Task List & Daily Task Board UI (`PySide6`)**
  - **Owner:** Desktop UI (PySide6)
  - **Depends On:** `M1-T3`, `M2-T1`
  - **Files:** `src/auditro/ui/views/{master_tasks_view.py,daily_tasks_view.py}`, `tests/ui/test_m2_tasks_ui.py`
  - **Details:**
    - `MasterTasksView`: Admin/Manager CRUD dialog, client/gate/priority/recurrence/default-assignee fields, active toggle.
    - `DailyTasksView`: Today's date (BS + AD), quick tabs (`All Today`, `Open Pool`, `My Tasks`, `Assigned/Picked`, `Done`), prominent owner pill (`Open` vs `Picked by: Sita` / `Assigned to: Ram`), one-click **Pick Task** (disabled once claimed), Admin **Assign / Reassign / Release** + **Generate Today's Tasks** button, live Realtime updates.
  - **Done When:** `pytest-qt` tests verify Open vs Claimed card states, shared owner visibility, conflict alert when already claimed, and Admin-only controls.
  - **Commit:** `feat(ui): build Master Task List and live Daily Task Board`

---

### Milestone 3 — Pure Rule Engine & `#bill` Golden Tests (`M3`)
> **Goal:** Pure Python `Decimal` rule engine runs `#bill` rules on official Excel template and typed submissions with ≥90% coverage on `rules/`.

- [x] **M3-T1: YAML Rule Loader, Parameter Schema & Pure Check Registry**
  - **Owner:** Core / Services
  - **Depends On:** `M0-T1`
  - **Files:** `src/auditro/rules/{models.py,loader.py,engine.py}`, `src/auditro/rules/checks/*.py`, `src/auditro/utils/words_np.py`, `rules/params/fy_2083_84.yaml`, `rules/approval_matrix.yaml`, `tests/unit/test_rules_engine.py`
  - **Details:** Zero PySide6/Supabase/IO inside `rules/`. Implement all check types from `RULES.md §4`, confidence-aware evaluation (`EXT-LOW`), whitelisted `Decimal` arithmetic AST, lakh/crore `words_np.py`, and strict load validation (`CONFIRM` guard in prod).
  - **Done When:** Unit + `hypothesis` tests pass; `mypy --strict` clean; ≥90% coverage on `rules/`.
  - **Commit:** `feat(rules): implement pure YAML rule loader and check engine`

- [x] **M3-T2: `#bill` Rule Set (`PARSE-001..003`, `BILL-001..026`), Excel Template & Golden Suite**
  - **Owner:** Core / Services
  - **Depends On:** `M3-T1`
  - **Files:** `rules/bill/ruleset.yaml`, `templates_xlsx/bill_v1.xlsx`, `src/auditro/pipeline/extract/bill_excel.py`, `tests/golden/bill/BILL-*/`, `tests/golden/test_bill_golden.py`
  - **Details:** Named-range Excel parser (`openpyxl` read-only), formula error detection (`#REF!`, `#DIV/0!`, `#N/A`), pass + fail Excel fixture per rule, full valid invoice regression test (`0 Blockers, 0 Majors`).
  - **Done When:** `pytest tests/golden/` passes 100%.
  - **Commit:** `feat(rules): add bill ruleset, excel template, and golden fixtures`

---

### Milestone 4 — Local Gate Checker UI, Ticket Lifecycle & `O2`–`O6` Outputs (`M4`)
> **Goal:** Staff can drag-and-drop a `#bill` Excel/native PDF in `auditro.exe`, run rules locally, save ticket rounds to Supabase, and export `O2`–`O6` PDF/XLSX files.

- [x] **M4-T1: Ticket State Machine, Safety Checks, `O2`–`O6` Generators & `TicketService` / `RuleService`**
  - **Owner:** Core / Services
  - **Depends On:** `M1-T2`, `M3-T2`
  - **Files:** `src/auditro/core/state_machine.py`, `src/auditro/pipeline/safety.py`, `src/auditro/pipeline/outputs/{findings_report.py,data_workbook.py,annotate.py,certificate.py}`, `src/auditro/data/repositories/{client_repo.py,ticket_repo.py,rule_repo.py}`, `src/auditro/services/{client_service.py,ticket_service.py,rule_service.py}`, `tests/unit/test_state_machine.py`, `tests/unit/test_outputs.py`
  - **Details:** Magic-byte validation, `.xlsm`/macro/bomb rejection, optional Windows Defender CLI scan, `O2`–`O6` generators (`reportlab`, `openpyxl`, `pypdf`), round diff calculation (`new`, `still_open`, `resolved`), `ClientService`, `TicketService`, `RuleService`.
  - **Done When:** State machine tests (≥90% cov), safety rejection tests, and `O2`–`O6` output generation tests pass.
  - **Commit:** `feat(gate): add ticket state machine, safety checks, and O2-O6 generators`

- [x] **M4-T2: Check File, Ticket Queue/Detail, Clients & Rules UI (`PySide6`)**
  - **Owner:** Desktop UI (PySide6)
  - **Depends On:** `M2-T2`, `M4-T1`
  - **Files:** `src/auditro/ui/views/{check_file_view.py,tickets_view.py,clients_view.py,rules_view.py}`, `tests/ui/test_m4_gate_ui.py`
  - **Details:** Drag-drop file checker (links optionally to a Daily Task), severity-grouped findings table + export `O2`–`O6` buttons, Ticket Queue & Detail with round tabs, Clients + Service Catalogue editor, Rules viewer & Dry Run.
  - **Done When:** `pytest-qt` tests pass for drag-drop check run, findings display, and client/rule views.
  - **Commit:** `feat(ui): add Check File, Tickets, Clients, and Rules desktop views`

---

### Milestone 5 — Local Tesseract 5 OCR Pipeline & Visual Verification Screen (`M5`)
> **Goal:** Scans, phone photos, HEIC, `.docx`, and mixed PDFs run local Tesseract 5 (`eng`+`nep`), extract fields with confidence, and open the PySide6 Verification Overlay when uncertain.

- [x] **M5-T1: Local OCR Preprocessing, Tesseract 5 Engine, Classifier & Field Extractor**
  - **Owner:** Core / Services
  - **Depends On:** `M4-T1`
  - **Files:** `src/auditro/pipeline/{normalize.py,ocr_preprocess.py,ocr_engine.py,classify.py}`, `src/auditro/pipeline/extract/{profiles.py,anchors.py,patterns.py,confidence.py,bill_ocr.py}`, `scripts/ocr_benchmark.py`, `tests/unit/test_ocr_extract.py`
  - **Details:** OpenCV preprocessing + multi-pass Tesseract 5 (`eng+nep`, Devanagari digit normalization), SHA-256 `ocr_pages` cache, keyword classifier (`Unrouted` fallback), 3-tier extractor + arithmetic retry (`RULES.md §4.1`), `EXT-001..005`.
  - **Done When:** Unit tests pass for classifier, extractor confidence thresholds, and 200+ doc benchmark script runs cleanly.
  - **Commit:** `feat(ocr): add local Tesseract 5 pipeline, classifier, and field extractor`

- [x] **M5-T2: PySide6 Split-Pane OCR Verification Overlay & Unrouted Routing UI**
  - **Owner:** Desktop UI (PySide6)
  - **Depends On:** `M4-T2`, `M5-T1`
  - **Files:** `src/auditro/ui/views/verify_view.py`, update `tickets_view.py` (Unrouted selector + Senior "Edits since OCR" panel), `tests/ui/test_m5_verify_ui.py`
  - **Details:** `QGraphicsView` zoom/pan page viewer with color-coded bounding boxes (`>=0.90` green, `0.70-0.90` amber, `<0.70` red), click field ↔ highlight box sync, keyboard-friendly edit form, "Save as layout profile".
  - **Done When:** `pytest-qt` tests verify bbox rendering, edit submission payload, and Senior edit audit panel.
  - **Commit:** `feat(ui): build PySide6 OCR verification overlay and unrouted routing UI`

---

### Milestone 6 — History Store (`HIST-01`..`13`), Waivers, Approvals & Reports (`M6`)
> **Goal:** Approved work populates immutable history atomically; `HIST-01`..`13` run on `#bill`; multi-step approval matrix, waivers, and Manager reports work end-to-end.

- [x] **M6-T1: History Statistics, `HIST-01`..`13` Rules, `ApprovalService` & `ReportService`**
  - **Owner:** Core / Services
  - **Depends On:** `M4-T1`, `M3-T2`
  - **Files:** `src/auditro/pipeline/history_stats.py`, `src/auditro/rules/checks/history.py`, `rules/bill/ruleset.yaml` (add `BILL-027`..`035`), `src/auditro/services/{approval_service.py,report_service.py}`, `tests/unit/test_history_checks.py`, `tests/golden/bill/BILL-027..035/`
  - **Details:** Pure `median`/`MAD`/`rapidfuzz` checks, `min_samples` & learning mode, approval matrix evaluation (`rules/approval_matrix.yaml`), waiver validation (blocks arithmetic/identity/exact-duplicate Blockers), staff task + gate KPIs + CSV export.
  - **Done When:** `hypothesis` order-invariance tests, `BILL-027..035` golden tests, and approval/waiver tests pass.
  - **Commit:** `feat(history): add HIST-01..13 checks, approval matrix, and report queries`

- [x] **M6-T2: Approvals Panel, Waivers Screen & Manager Reports UI (`PySide6`)**
  - **Owner:** Desktop UI (PySide6)
  - **Depends On:** `M4-T2`, `M6-T1`
  - **Files:** `src/auditro/ui/views/{waivers_view.py,reports_view.py}`, update `tickets_view.py` (Approve/Return/Release/Waive controls), `tests/ui/test_m6_review_reports_ui.py`
  - **Details:** Approval timeline + mandatory return comment + Waive modal on eligible findings; Waivers & legacy backfill confirmation screen; Manager Reports KPIs + CSV export button.
  - **Done When:** `pytest-qt` tests verify role-gated approval/report controls and CSV export trigger.
  - **Commit:** `feat(ui): add approval workflow, waivers, and manager reports views`

---

### Milestone 7 — Optional Single-PC `n8n` Automation & Google Drive Sync (`M7`)
> **Goal:** Optional native `n8n` on 1 always-on PC handles 24/7 IMAP/SMTP intake, threaded replies (`O1`), Google Drive `Inbox/` watching, and daily task scheduling; `.exe` supports per-user Drive OAuth upload/fetch.

- [x] **M7-T1: Per-User Drive OAuth Service in `.exe` + Native `n8n` Workflow Templates**
  - **Owner:** Core / Automation + UI (`settings_view.py`)
  - **Depends On:** `M6-T1`
  - **Files:** `src/auditro/services/drive_service.py`, `src/auditro/ui/views/settings_view.py`, `n8n/{mail_intake.json,drive_intake.json,daily_task_generator.json,sla_reminders.json,threaded_reply.json}`, `tests/unit/test_drive_service.py`
  - **Details:**
    - `.exe`: Per-user Google OAuth PKCE stored in `keyring` (`drive.readonly` / `drive.file`) for fetching Drive files and uploading `O2`–`O6` to `GateOutput/` (never creates share links).
    - `n8n`: Importable JSON workflows for single-PC native `n8n` (`npm install -g n8n`) covering IMAP `#bill` intake, Drive `Inbox/` watch, `08:00` BS/AD daily task generation, SLA alerts, and threaded `O1` replies.
  - **Done When:** Drive service unit tests pass; `n8n` workflow JSONs validate cleanly and document required single-PC credentials.
  - **Commit:** `feat(automation): add per-user Drive OAuth service and native n8n workflows`

---

### Milestone 8 — Optional OpenRouter Free AI Advisor (`M8`)
> **Goal:** Opt-in, PII-redacted advisory helper (`Info` summary, reply draft, `Unrouted` gate suggestion) using user's free OpenRouter key in `keyring`.

- [x] **M8-T1: `AIAdvisorService` (PII-Redacted OpenRouter Client) & Settings/Drawer UI**
  - **Owner:** Core / Services + Desktop UI (PySide6)
  - **Depends On:** `M0-T1`, `M7-T1`
  - **Files:** `src/auditro/services/ai_advisor.py`, update `src/auditro/ui/views/{settings_view.py,check_file_view.py,tickets_view.py}`, `tests/unit/test_ai_advisor.py`
  - **Details:** Strict PII redaction before HTTP call (`httpx`, 15s timeout); graceful fallback on `429`/offline; amber **`AI Advisory (Info — verify manually)`** badge; never alters rule verdicts.
  - **Done When:** Unit tests prove PII is stripped before outbound payload, `429`/timeout never crashes, and `advisory_only=True` is enforced.
  - **Commit:** `feat(ai): add optional PII-redacted OpenRouter free advisory helper`

---

### Milestone 9 — Packaging, Inno Setup Installer, Ops Runbooks & Pilot (`M9`)
> **Goal:** Distributable `AuditroSetup-x.y.z.exe` tested on clean Windows laptops; Tesseract bundled; `CONFIRM` tax parameters finalized; pilot metrics reviewed.

- [x] **M9-T1: Inno Setup Installer, Update Checker, Backup Scripts & Runbooks**
  - **Owner:** Packaging + Ops
  - **Depends On:** `M7-T1`, `M8-T1`
  - **Files:** `auditro.spec` (final w/ Tesseract/assets), `installer/auditro.iss`, `scripts/backup_supabase.ps1`, `docs/runbooks/01..06.md`
  - **Details:** Build `--onedir` `.exe` + Inno Setup installer (`%LOCALAPPDATA%\Programs\Auditro`), verify zero secrets in `dist/Auditro/`, run `CONFIRM` audit on `fy_2083_84.yaml`, execute backup/restore drill and 1-month staff pilot.
  - **Done When:** Clean Windows laptop installs and runs `AuditroSetup.exe` without Python pre-installed; zero duplicate task claims; pilot targets met.
  - **Commit:** `build(release): add Inno Setup installer, backup script, and pilot runbooks`

---

### Milestone 10 — Additional Gates Expansion (`M10`)
> **Goal:** Add `#vat`, `#tds`, `#ledger`, `#bank`, `#payroll`, `#itr`, `#mail` one gate at a time without modifying `core/` or `rules/engine.py`.

- [x] **M10-T1..T7: Per-Gate Expansion Template**
  - **Gates in order:** `#vat`, `#tds`, `#ledger`, `#bank`, `#payroll`, `#itr`, `#mail`
  - **Files per gate:** `rules/<gate>/ruleset.yaml`, `templates_xlsx/<gate>_v1.xlsx`, `src/auditro/pipeline/extract/<gate>.py`, optional `O7` output, `tests/golden/<gate>/*`
  - **Done When:** Golden tests pass, senior peer review approved, Rule Approver activates version.
  - **Commit:** `feat(gate-<name>): add <gate> ruleset, parser, and golden tests`

---

## 5. Current Status & Remaining Work

- **Delivered in the plan:** M0–M10 are marked complete above, covering the desktop foundation, service layers, gate checks, task workflows, and seven additional gates.
- **Open Task IDs:** 30 task items remain open below: 29 top-level IDs plus the M13-T1A PDF/A subtask. Most feature code has local implementations and waits for a dedicated owner Supabase project or external integration environment; local gaps remain for PDF/A conformance, additional firm-approved gate rules, installer/pilot validation, and the final integrated acceptance pass.
- **Current work:** M11-T1 standardizes the desktop experience. M12-T1 through M12-T11 have local implementation work for Master/Daily tasks, ticket lifecycle, atomic submission, source/OCR verification, server approval plans, historical state reporting, Realtime subscriptions, and scoped activity. M13-T5 has scoped report filters and local metrics; M13-T10 has same-ticket corrected rounds and finding diffs; M13-T11 has the Daily Task-to-ticket workflow. M14-T3 adds worker source/OCR evidence persistence through migration `0024`; M13-T12 adds Admin staff and client access management with migration `0025` and a protected invitation function; M13-T2 adds released-bill history capture and client-scoped history loading through migration `0026`; M13-T3 adds Drive revision review, GateOutput uploads, and access audit through migration `0028`; M13-T1 persists Unrouted tickets and routing through migration `0027`. M13-T1 PDF/A conformance, M13-T6 gate expansion, and M13-T8 installer/pilot remain open. Supabase, Drive, Gmail, n8n, and Windows pilot validation remain owner/environment dependent.
- **Waiting for owner input:** M11-T2 needs the Supabase project configuration and credentials before live Auth, RLS, migration, and Realtime behavior can be checked. No live project access has been attempted.
- **Release readiness remains:** M11-T3 covers a clean Windows install and the staff pilot. These operational steps require the live project and firm sign-off for any tax parameters marked `CONFIRM`.

### Pause checkpoint — 2026-12-23

Pause implementation here until the dedicated integration environment and firm-owned decisions below are available. The open task count remains **30**: 29 top-level IDs plus the M13-T1A PDF/A subtask. Several open IDs have local implementations; they remain open until their live acceptance criteria are verified.

- **Verified local state:** The full suite completed with 186 passed and 5 skipped. Ruff, strict mypy, and Bandit passed. An isolated PyInstaller onedir bundle built successfully and its executable remained active through a 5-second startup smoke check. The five skips are live intake and task-comment RPC checks that require the owner test project.
- **Latest feature state:** M13-T3 has local Drive revision checks, client-folder GateOutput uploads, partial-upload retry handling, and migration `0028_drive_access_audit_rpc.sql`. Migration `0028` has not been applied to a Supabase project, and Drive/OAuth/RLS behavior has not been live-tested.
- **Resume with owner environment:** Apply migrations in order through `0028` to a dedicated Supabase test project; configure the desktop with the project URL and anon key; provide test staff roles/tokens and a test client; then run the integration suite. Keep any service-role key in a secure local credential store and out of Git and the staff executable.
- **Resume with external integrations:** Configure a test Google OAuth client and client-scoped Drive fixtures, then configure a dedicated company test mailbox and n8n credentials to validate the email and threaded-reply path. Install/locate Tesseract and Inno Setup before clean-installer checks.
- **Firm decisions still required:** Approve the remaining gate rules and tax parameters, BS compliance dates and holiday policy, and the PDF/A converter, redistribution terms, and conformance validator. Do not enable affected production checks or reminders until those sources and choices are approved.

No live Supabase, Drive, Gmail, n8n, installer, or pilot behavior is claimed as verified at this checkpoint.

## 6. Desktop UX & Release Readiness (`M11`)

### Milestone 11 — Desktop UX & Release Readiness (`M11`)
> **Goal:** Make the desktop workspace coherent and comfortable for daily use, then close live service and pilot gates when project configuration is available.

- [x] **M11-T1: Unify the Light Workspace & Daily Task Board**
  - **Owner:** Desktop UI (PySide6)
  - **Depends On:** `M0-T2`, `M2-T2`, `M4-T2`
  - **Files:** `assets/icons/**`, `assets/README.md`, `documents/{README.md,TASK.md,CONVENTIONS.md}`, `src/auditro/ui/{app_window.py,theme.py}`, `src/auditro/ui/views/{daily_tasks_view.py,master_tasks_view.py,activity_view.py,check_file_view.py}`, `src/auditro/main.py`
  - **Details:** Apply a white and soft-blue visual system, consistent Lucide SVG navigation icons, grouped role-aware navigation, compact account/date context, table and form states, task summary cards and empty states, subtle view/banner fades, and a working asynchronous Sign Out flow.
  - **Done When:** The desktop UI is manually inspected at desktop size, role navigation remains intact, task states are clear with and without data, offline cloud pages explain the connection requirement, and Sign Out is wired through the asynchronous auth worker. Live Auth transitions are verified under `M11-T2`.
  - **Commit:** `style(ui): refresh desktop workspace with light theme`

- [ ] **M11-T2: Connect & Validate the Live Supabase Workspace**
  - **Owner:** Core / Services + Desktop UI
  - **Depends On:** `M1-T1`, `M1-T2`, `M2-T1`, `M11-T1`
  - **Files:** `.env` (local only; never commit), `src/auditro/data/**`, `src/auditro/services/**`, `src/auditro/ui/**`, `supabase/migrations/**`
  - **Details:** Use the project URL and public anon key supplied by the owner, verify sign-in and inactive-user rejection, check role-scoped RLS access, daily task claim visibility, and activity/task Realtime updates. Record any migration or policy corrections in numbered SQL migrations.
  - **Done When:** The supplied project accepts the documented flows for active and inactive roles, and all required schema changes are represented in versioned migrations.
  - **Status:** Waiting for the owner to provide Supabase project configuration.

- [ ] **M11-T3: Clean Windows Install & Pilot Sign-Off**
  - **Owner:** Packaging + Operations
  - **Depends On:** `M9-T1`, `M11-T2`
  - **Files:** `auditro.spec`, `installer/auditro.iss`, `docs/runbooks/**`, release artifacts
  - **Details:** Install on a clean Windows machine, check packaged assets and secret boundaries, run the backup/restore procedure, confirm tax parameters marked `CONFIRM`, and review the staff pilot metrics.
  - **Done When:** Install and restore are successful, the partner and senior reviewers sign off rule values, and the staff pilot meets its agreed targets.
  - **Commit:** `build(release): validate installer and pilot readiness`

## 7. Online Feature Completion (`M12`)

### Milestone 12 — Task Management & Workflow Completion (`M12`)
> **Goal:** Complete the connected Master Task → Daily Task → Gate review flow. Shared task records stay in Supabase and are not stored in a local task database.

- [x] **M12-T1: Complete Master Task Management**
  - **Owner:** Desktop UI + Core / Services
  - **Depends On:** `M2-T1`, `M2-T2`
  - **Files:** `src/auditro/ui/views/master_tasks_view.py`, `src/auditro/ui/app_window.py`, `src/auditro/services/task_service.py`, `tests/ui/test_m2_tasks_ui.py`
  - **Details:** Support create, edit, pause/reactivate, client, gate, priority, recurrence, estimated minutes, and default assignee. Load client and staff choices from connected services and keep all writes behind `TaskService`.
  - **Done When:** Managers can create, edit, pause, and reactivate catalogue entries; seniors can review them; all writes go through `TaskService`. Live Supabase persistence is checked under `M11-T2`.
  - **Commit:** `feat(tasks): complete Master Task management`

- [x] **M12-T2: Add Manager Assignment to the Daily Task Board**
  - **Owner:** Desktop UI + Core / Services
  - **Depends On:** `M2-T1`, `M2-T2`, `M12-T1`
  - **Files:** `src/auditro/ui/views/daily_tasks_view.py`, `src/auditro/services/task_service.py`, `supabase/migrations/0003_task_assignment_guards.sql`, `tests/ui/test_m2_tasks_ui.py`
  - **Details:** Allow managers/admins to assign and reassign dated tasks to active staff, require a reason when changing an existing owner, and refresh the shared owner state after the RPC succeeds.
  - **Done When:** Admins and managers can assign dated tasks to active staff, reassignments require an audit reason in the UI and RPC, and successful RPC responses refresh the shared owner display. Live migration and role behavior are checked under `M11-T2`.
  - **Commit:** `feat(tasks): add manager assignment to Daily Task Board`

- [x] **M12-T3: Schedule One-off Daily Tasks from the Master Catalogue**
  - **Owner:** Desktop UI + Core / Services + Core / DB
  - **Depends On:** `M2-T1`, `M2-T2`, `M12-T1`, `M12-T2`
  - **Files:** `src/auditro/ui/views/daily_tasks_view.py`, `src/auditro/services/task_service.py`, `src/auditro/data/repositories/task_repo.py`, `supabase/migrations/0004_one_off_daily_tasks.sql`
  - **Details:** Let Admin/Manager place an active Master Task with recurrence `none` onto a selected AD/BS date. Keep ownership defaults and enforce one task per Master Task/date in an idempotent RPC.
  - **Done When:** One-off catalogue work appears on the chosen Daily Task Board and repeated requests do not create duplicates. Live RPC checks remain under `M11-T2`.
  - **Commit:** `feat(tasks): schedule one-off Daily Tasks from Master Tasks`

- [x] **M12-T4: Complete Master Task Recurrence Scheduling**
  - **Owner:** Desktop UI + Core / Services + Core / DB
  - **Depends On:** `M2-T1`, `M2-T2`, `M12-T1`
  - **Files:** `src/auditro/data/{dtos.py,repositories/task_repo.py}`, `src/auditro/services/task_service.py`, `src/auditro/ui/views/master_tasks_view.py`, `supabase/migrations/0005_complete_master_task_recurrence.sql`
  - **Details:** Store schedule rules for weekly weekday, monthly day, quarterly month/day, and annual month/day recurrence. Generate quarterly and annual tasks and use the final calendar day when a selected monthly date is shorter than the target day.
  - **Done When:** Every recurrence offered by Master Task management has an editable rule and generates dated Daily Tasks on matching dates. Live RPC behavior is checked under `M11-T2`.
  - **Commit:** `feat(tasks): complete Master Task recurrence scheduling`

- [x] **M12-T5: Route Unrouted Tickets to a Client and Gate**
  - **Owner:** Core / Services + Desktop UI + Core / DB
  - **Depends On:** `M4-T1`, `M4-T2`, `M6-T1`
  - **Files:** `src/auditro/data/repositories/ticket_repo.py`, `src/auditro/services/ticket_service.py`, `src/auditro/ui/views/tickets_view.py`, `src/auditro/ui/app_window.py`, `supabase/migrations/0006_route_unrouted_tickets.sql`
  - **Details:** Add an accessible-client selector, route to any supported gate including `mail`, and persist both fields in a role- and client-access-checked RPC. Align ticket and round repository fields with the schema and load findings by their owning round.
  - **Done When:** An active staff member can route an Unrouted ticket to an accessible client and gate; the app enters `Parsed`, records the activity, and displays the routed ticket. Live RPC validation remains under `M11-T2`.
  - **Commit:** `feat(tickets): route unrouted tickets by client and gate`

- [x] **M12-T6: Wire Ticket Approval, Return, and Release Actions**
  - **Owner:** Core / Services + Desktop UI + Core / DB
  - **Depends On:** `M4-T1`, `M6-T1`, `M6-T2`, `M12-T5`
  - **Files:** `src/auditro/services/approval_service.py`, `src/auditro/ui/views/tickets_view.py`, `src/auditro/ui/app_window.py`, `supabase/migrations/0007_ticket_review_actions.sql`
  - **Details:** Route the queue controls through `ApprovalService`. Use dedicated Supabase RPCs that enforce eligible starting states and roles, require a return reason, record the approval row, and write append-only activity.
  - **Done When:** Approve records an approval, Return requires a reason, and Release only works after approval. Live RPC behavior remains under `M11-T2`.
  - **Commit:** `feat(tickets): wire approval review actions`

- [ ] **M12-T7: Connect Ticket Review to OCR Verification** *(private source upload, document/OCR/field persistence, Ticket Review loading, OCR verification, deterministic recheck, and round creation are implemented locally; live storage/RLS/RPC validation remains open)*
  - **Owner:** Core / Services + Desktop UI
  - **Depends On:** `M4-T1`, `M5-T1`, `M5-T2`, `M11-T2`
  - **Files:** `src/auditro/data/{dtos.py,repositories/**}`, `src/auditro/services/**`, `src/auditro/ui/views/{check_file_view.py,tickets_view.py,verify_view.py}`, `supabase/migrations/**`
  - **Details:** Migration `0019_ticket_source_and_ocr_evidence.sql` creates a private 50 MB source bucket, client-scoped storage policies, and one atomic desktop ticket RPC for source metadata, OCR pages, extracted fields, findings, and submission data. Ticket Review loads saved sources and OCR page images; verified fields run through the shared deterministic engine and become a new ticket round with an audit event and finding diff. Migration `0024_worker_source_and_ocr_evidence.sql` stages worker uploads under the active intake lease and attaches source/OCR evidence in the existing atomic worker submission transaction. Live Storage and RPC validation remains open.
  - **Done When:** A real submitted document can be opened, verified, re-evaluated, and reviewed without placeholder data. Local checks pass; SQL execution, bucket behavior, and role/client RLS need owner-project validation.
  - **Commit:** `feat(ocr): connect ticket review and field verification`

- [ ] **M12-T8: Finish Realtime Refresh and Review Reporting** *(scoped CSV, current/historical ticket-state metrics, async authenticated Realtime subscriptions, and publication migration are implemented locally; owner-project connection/RLS validation remains open)*
  - **Owner:** Core / Services + Desktop UI
  - **Depends On:** `M1-T2`, `M2-T1`, `M6-T1`, `M11-T2`
  - **Files:** `src/auditro/data/**`, `src/auditro/services/{activity_service.py,task_service.py,report_service.py}`, `src/auditro/ui/views/{activity_view.py,daily_tasks_view.py,reports_view.py}`
  - **Details:** Migration `0021_ticket_status_history.sql` records ticket status and round transitions, with a baseline snapshot for existing tickets rather than invented legacy history. Reports calculate average completed time in each status alongside current-state age and export both metrics using loaded filters. `RealtimeService` runs the async Supabase channel on a background asyncio thread; migration `0022_workspace_realtime_publication.sql` publishes ID-only changes for Daily Tasks, Activity Monitor, and Tickets. Qt coalesces events and refetches rows under the signed-in RLS session; manual Refresh remains available.
  - **Done When:** Task ownership and staff activity update across clients without manual refresh, and exported reports match their on-screen scope. Historical status duration begins at migration `0021`; pre-migration transitions cannot be reconstructed. Local calculations/subscription tests pass; publication, auth refresh, Realtime permissions, and delivery require owner-project validation.
  - **Commit:** `feat(workspace): finish realtime task and activity updates`

- [x] **M12-T9: Persist Check Results as Atomic Ticket Submissions**
  - **Owner:** Core / Services + Core / DB
  - **Depends On:** `M4-T1`, `M4-T2`, `M12-T5`
  - **Files:** `src/auditro/data/repositories/ticket_repo.py`, `src/auditro/services/ticket_service.py`, `supabase/migrations/0008_atomic_ticket_submission.sql`
  - **Details:** Allocate the ticket number with its required BS year and save the ticket, round, serialized bill submission, findings, and activity event in one RPC using the schema's actual keys.
  - **Done When:** Submit Ticket creates a complete ticket with a readable round and findings, or saves nothing when validation fails. Live RPC behavior remains under `M11-T2`.
  - **Commit:** `feat(tickets): persist check results atomically`

- [ ] **M12-T10: Enforce Multi-step Approval Matrix and Escalation** *(ordered server plan, amount/risk escalation, per-step role enforcement, submitter exclusion, and Ticket Review path display are implemented locally; SQL/RLS and owner-project validation remain open)*
  - **Owner:** Core / Services + Core / DB + Desktop UI
  - **Depends On:** `M6-T1`, `M12-T6`, `M12-T7`
  - **Files:** `rules/approval_matrix.yaml`, `src/auditro/services/approval_service.py`, `src/auditro/data/{dtos.py,repositories/**}`, `src/auditro/ui/views/tickets_view.py`, `supabase/migrations/**`
  - **Details:** Migration `0020_server_enforced_approval_matrix.sql` stores the server-owned matrix version and creates a durable step plan for every passing ticket round. It applies the gate, extracted amount, and client-risk rules from `rules/approval_matrix.yaml`, locks the ticket, enforces the next role, prevents submitter/repeated approval, and changes to `Approved` only after the final step. Ticket Review shows the ordered plan and enables approval for the next role only.
  - **Done When:** Base and escalation paths in `approval_matrix.yaml` are enforced by Supabase and visible in Ticket Detail. The local code, test suite, and migration review are complete; SQL, concurrent approvals, and RLS need an owner test project.
  - **Commit:** `feat(tickets): enforce multi-step approval matrix`

- [x] **M12-T11: Add Activity Monitor Filters and Scoped CSV Export**
  - **Owner:** Core / Services + Desktop UI
  - **Depends On:** `M1-T2`, `M11-T2`
  - **Files:** `src/auditro/data/repositories/activity_repo.py`, `src/auditro/services/activity_service.py`, `src/auditro/ui/views/activity_view.py`
  - **Details:** Add staff, action, entity, client, and date-range filters with local search. Export exactly the rows visible after those filters.
  - **Done When:** Filter choices query the matching activity scope, the date range uses Kathmandu calendar days, and CSV output matches the visible table rows.
  - **Commit:** `feat(activity): add scoped filters and CSV export`

---

## 8. Documented Feature Completion Backlog (M13)

The initial task plan marked several milestones complete before all acceptance criteria in the working documents were connected to the desktop app. This section tracks the remaining documented product scope against the current source tree. It does not replace the Master Task List and Daily Task Board inside Auditro.

- [ ] **M13-T1: Enable Multi-format Gate Intake and Searchable PDF Output** *(local PDF/image/DOCX pipeline, deterministic #bill check, field review, searchable O5 text layer, desktop/worker source and OCR evidence persistence, and persisted Unrouted routing are implemented; PDF/A conformance remains open)*
  - **Owner:** Pipeline + Desktop UI
  - **Depends On:** `M4-T1`, `M5-T1`, `M5-T2`
  - **Files:** `src/auditro/pipeline/{normalize.py,ocr_engine.py,extract/**,outputs/**}`, `src/auditro/services/ticket_service.py`, `src/auditro/ui/views/{check_file_view.py,verify_view.py}`, `pyproject.toml`
  - **Details:** Wire supported PDF, scan, photo, DOCX, and Excel paths through normalization, OCR, classification, extraction, confidence handling, and the `#bill` rule engine. O5 currently has a searchable text layer but not PDF/A conformance. Low-confidence or ambiguous submissions can persist as NeedsVerification or Unrouted with source and OCR evidence; Ticket Review can route Unrouted tickets to the client and supported `bill` gate.
  - **Done When:** Check File accepts each documented supported input, ambiguous documents persist to Unrouted, low-confidence required fields require verification, and scanned PDFs produce searchable O5. Migration `0027` stores source-backed Unrouted submissions and routes them to an authorized client and `bill` gate. PDF/A conformance and installed Tesseract validation remain open.
  - [ ] **M13-T1A: Produce and Validate PDF/A O5** *(open; requires a selected redistribution-safe converter and conformance validator)*
    - **Details:** Preserve the searchable OCR text layer while converting O5 to a firm-approved PDF/A conformance level. Choose a converter deployment/license and validator for the Windows app; verify representative native, scanned, and image-only inputs.
    - **Done When:** O5 preserves searchable Unicode text and visual page content, and every supported output class passes the approved PDF/A validator in both development and packaged Windows builds.
  - **Commit:** `feat(ocr): enable multi-format gate intake`

- [ ] **M13-T2: Complete History-aware Review and Waiver Evidence** *(local released-bill history capture/backfill, scoped history RPC, desktop/Drive check loading, and regression coverage are implemented; live migration and waiver/RLS validation remain open)*
  - **Owner:** Core / Services + Core / DB + Desktop UI
  - **Depends On:** `M6-T1`, `M6-T2`, `M12-T7`
  - **Files:** `src/auditro/pipeline/history_stats.py`, `src/auditro/rules/checks/history.py`, `src/auditro/services/**`, `src/auditro/ui/views/{tickets_view.py,waivers_view.py}`, `supabase/migrations/**`
  - **Details:** Migration `0026_approved_bill_history_context.sql` captures invoice and line-rate facts only when a bill ticket reaches Released, backfills already released tickets idempotently, and exposes same-client released history, verified counterparties, and active waiver reasons through an authenticated access-checked RPC. The desktop local and Drive Link Gate checks load that context before using the same deterministic rules. Existing waiver RPCs retain role, reason, expiry, and activity audit. Keep Blocker arithmetic and identity findings non-waivable.
  - **Done When:** The documented HIST-01 through HIST-13 checks run from real released same-client history and eligible waivers suppress only their scoped finding until expiry. Local parser/structural regressions pass; migration, RLS, release-trigger, and waiver behavior still require a dedicated owner test project.
  - **Commit:** `feat(history): complete history review and waivers`

- [ ] **M13-T3: Connect Google Drive Sources and Gate Outputs** *(per-user OAuth, client-folder authorization, pinned source persistence, changed-revision review, private GateOutput upload, and authenticated audit RPC are implemented locally; live validation remains open)*
  - **Owner:** Core / Services + Desktop UI + Core / DB
  - **Depends On:** `M12-T7`, `M13-T1`, `M11-T2`
  - **Files:** `src/auditro/services/drive_service.py`, `src/auditro/ui/views/{check_file_view.py,tickets_view.py,settings_view.py}`, `supabase/migrations/**`
  - **Details:** Per-user OAuth PKCE keeps refresh tokens in Windows Credential Manager. Drive links and client parent chains are validated before download; saved source revision and MD5 are compared with current Drive metadata in Ticket Review. Check File can create or reuse the selected client's private `GateOutput` folder and upload generated O2–O6 without update/overwrite calls. Migration `0028` exposes a narrow authenticated append-only audit RPC for checks, downloads, uploads, and revision checks.
  - **Done When:** Local checks prove same-client access, revision changes are warned before approval, uploads create new Drive files under the selected client's folder, and audit events contain no URL or file content. Live Drive ACL, OAuth, audit RPC/RLS, and shared-drive validation remain pending until the owner test project is available.
  - [x] **M13-T3A: Add Drive Access Audit RPC** *(implemented locally; live RLS test pending)*
    - **Done When:** Active staff can append only approved action/result values through the authenticated RPC; the table remains inaccessible for direct mutation and the event stores no link or document content. Migration `0028` and local tests exist.
  - [x] **M13-T3B: Warn on Changed Drive Revisions** *(implemented locally; live Drive test pending)*
    - **Done When:** Ticket Review compares the pinned revision and MD5 with current metadata under the configured client folder and warns when the source changed or cannot be confirmed.
  - [x] **M13-T3C: Upload Gate Outputs to Client Drive** *(implemented locally; live Drive test pending)*
    - **Done When:** Generated outputs are created in the selected client's private `GateOutput` folder without overwrite; retry skips outputs already created during a partial upload.
  - **Commit:** `feat(drive): connect source documents and gate outputs`

- [x] **M13-T4: Complete Optional AI Advisory Settings and Review UI**
  - **Owner:** Core / Services + Desktop UI
  - **Depends On:** `M8-T1`
  - **Files:** `src/auditro/services/ai_advisor.py`, `src/auditro/core/pii_redactor.py`, `src/auditro/ui/views/{settings_view.py,tickets_view.py}`, `tests/{unit/test_ai_advisor.py,ui/test_m13_ai_advisor.py}`
  - **Details:** Store the user's API key, supported model choice, and explicit opt-in in the current Windows profile. Add redacted rule-summary and correction-reply actions in Ticket Review. Send only rule IDs and severities from tickets; label generated text as advisory, and show network/rate-limit failures inline without blocking core work.
  - **Done When:** AI stays disabled without a saved user key and explicit opt-in; PAN, bank account, email, phone, amount, invoice IDs, and known client names are redacted; supported summary/reply actions are available in ticket review; advice cannot change findings or ticket state; and focused service/UI checks pass.
  - **Commit:** `feat(ai): add opt-in advisory review tools`

- [ ] **M13-T5: Complete Review Reports and Remaining Activity Metrics** *(date/client/staff-scoped report queries, overdue and unstarted tasks, task estimate vs logged timer minutes, current and historical ticket-state duration, and scoped CSV export are implemented locally; live scope validation remains open)*
  - **Owner:** Core / Services + Desktop UI
  - **Depends On:** `M6-T1`, `M12-T8`, `M12-T11`
  - **Files:** `src/auditro/data/dtos.py`, `src/auditro/services/{report_service.py,activity_service.py}`, `src/auditro/ui/views/{reports_view.py,activity_view.py}`
  - **Details:** Add report date/client/staff scope, SLA and idle-task measures, actual vs estimated task minutes, time-in-state, and CSV export for the loaded scope. Idle means an open/assigned/claimed task that has not started; overdue means an unfinished task past `due_at`. Migration `0021_ticket_status_history.sql` records ticket status and round changes and adds a dated baseline for existing tickets. Reports show average completed time in each status alongside current-state age. Keep staff completion, first-pass rate, average rounds, and failed-rule metrics visible.
  - **Done When:** Every local report metric follows the selected scope and exported CSV values match the on-screen report. Local unit/UI checks pass; live data/RLS validation remains pending. The migration does not invent pre-migration transition history.
  - **Commit:** `feat(reports): complete scoped review metrics`

- [ ] **M13-T6: Expose Additional Gate Workflows**
  - **Owner:** Rules + Pipeline + Desktop UI
  - **Depends On:** `M10-T1`, `M13-T1`
  - **Files:** `rules/{vat,tds,ledger,bank,payroll,itr,mail}/`, `src/auditro/pipeline/extract/**`, `src/auditro/services/ticket_service.py`, `src/auditro/ui/views/{check_file_view.py,rules_view.py}`
  - **Details:** Connect the documented gate-specific extractors, rules, parameters, and golden fixtures to Check File and dry-run flows. Keep any tax rate or threshold marked `CONFIRM` blocked from production approval until a senior verifies its source.
  - **Done When:** Each advertised gate has a supported input model, working deterministic checks, pass/fail fixtures, and senior-approved production parameters.
  - **Commit:** `feat(gates): enable documented review workflows`

- [ ] **M13-T7: Deliver Optional n8n Intake and Reminder Workflows**
  - **Owner:** Automation + Core / DB
  - **Depends On:** `M7-T1`, `M13-T3`
  - **Files:** `n8n/**`, `documents/OPERATIONS.md`, `documents/DRIVE_INTEGRATION.md`
  - **Details:** Add exportable native n8n workflows for mail intake/threaded replies, Drive inbox intake, Kathmandu daily task generation, and SLA reminders. Keep service credentials on the single automation PC.
  - **Done When:** Workflow JSONs are documented, idempotent, and ready for owner-configured credentials and pilot validation.
  - **Commit:** `feat(automation): add documented n8n workflows`

- [ ] **M13-T8: Complete Installer, Update, and Pilot Readiness**
  - **Owner:** Build / Release + Operations
  - **Depends On:** `M9-T1`, `M11-T2`, `M11-T3`
  - **Current blocker:** Inno Setup Compiler and Tesseract were not found in PATH or standard Windows install locations. The Python onedir build can still be validated separately from a clean user-profile install, OCR runtime packaging, and the partner pilot.
  - **Files:** `auditro.spec`, `installer/**`, `.github/workflows/**`, `documents/OPERATIONS.md`
  - [x] **M13-T8A: Smoke-build and launch the PyInstaller bundle**
    - **Done When:** A clean onedir bundle builds into an isolated output folder and its executable stays running through a short offscreen startup smoke check. This was run locally; it does not validate installed Tesseract, Inno Setup, or Supabase.
  - **Details:** Package the desktop app and OCR assets, produce the per-user Inno Setup installer, add a safe release-version check, and document backup/restore and clean-install runbooks.
  - **Done When:** A clean Windows install can sign in, use configured OCR, and update from a signed-off release; pilot checks are recorded with owner-provided Supabase settings.
  - **Commit:** `build(release): complete installer and pilot readiness`

- [x] **M13-T9: Complete Client and Service Catalogue Lifecycle**
  - **Owner:** Core / Services + Desktop UI + Core / DB
  - **Depends On:** `M1-T1`, `M11-T2`
  - **Files:** `src/auditro/data/repositories/client_repo.py`, `src/auditro/services/client_service.py`, `src/auditro/ui/views/clients_view.py`, `supabase/migrations/0009_client_catalog_activity.sql`
  - **Details:** Finish client and service catalogue create/edit/archive flows. Audit every mutation and enforce RLS for client-scoped files and tickets.
  - **Done When:** Authorized users can create, edit, and deactivate client and service records, and each change is auditable without logging client values. Live RLS behavior remains tracked under `M11-T2`.
  - **Commit:** `feat(clients): complete client and service catalogue management`

- [ ] **M13-T10: Add Ticket Resubmission and Round Comparison** *(corrected-file routing, OCR correction rechecks, same-ticket round RPC, finding diffs, and finalized-ticket guards are implemented locally; live RPC/concurrency validation remains open)*
  - **Owner:** Core / Services + Desktop UI + Core / DB
  - **Depends On:** `M12-T7`, `M12-T9`
  - **Files:** `src/auditro/data/{dtos.py,repositories/ticket_repo.py}`, `src/auditro/services/ticket_service.py`, `src/auditro/ui/views/{check_file_view.py,tickets_view.py}`, `supabase/migrations/**`
  - **Details:** Route a corrected file from Ticket Review back to Check File, then append its result to the same ticket. OCR correction verification uses that same atomic round path. Preserve prior rounds; mark new, still-open, and resolved findings in the new round. Lock the ticket and refuse a round after approval, release, or cancellation.
  - **Done When:** Reviewers can inspect each round and submitter corrections without creating a duplicate ticket or changing a finalized ticket. Local round/service/UI checks pass; concurrent calls, row locks, and live RLS remain pending.
  - **Commit:** `feat(tickets): add round-based resubmission`

- [ ] **M13-T11: Link Daily Task Progress to Gate Review** *(task-to-check handoff, atomic ticket/task linking, review-state synchronization, completion notes, and local regressions implemented; owner-project migration and concurrency validation remain pending)*
  - **Owner:** Core / Services + Desktop UI + Core / DB
  - **Depends On:** `M12-T1`, `M12-T9`, `M13-T1`
  - **Files:** `src/auditro/data/{dtos.py,repositories/task_repo.py}`, `src/auditro/services/{task_service.py,ticket_service.py}`, `src/auditro/ui/views/{daily_tasks_view.py,check_file_view.py}`, `supabase/migrations/**`
  - **Details:** Carry an assigned in-progress Daily Task into Check File with its client and gate selected. Atomically create/link a first ticket, or append a returned task's correction to its existing ticket. Synchronize task state to review, back to in-progress after a return, and to Done only after ticket release. Require an auditable note to complete a general task; enforce both completion rules in the database as well as the service/UI.
  - **Done When:** Local unit/UI tests pass for the task handoff, task-linked RPC arguments, completion policy, and migration shape. On the owner project, a gate task moves through ticket review states and finishes only when its linked ticket is released; non-gate tasks require a note. Owner-project migration, RLS, and concurrent submission checks remain pending.
  - **Commit:** `feat(tasks): link daily task progress to gate reviews`

- [ ] **M13-T12: Add Admin Staff and Client Access Management** *(local Staff & Access view, guarded profile/client access RPCs, and protected company-email invite function are implemented; deployment, mail delivery, and live RLS validation remain pending)*
  - **Owner:** Core / Services + Desktop UI + Core / DB
  - **Depends On:** `M1-T1`, `M11-T2`
  - **Files:** `src/auditro/data/{dtos.py,repositories/**}`, `src/auditro/services/**`, `src/auditro/ui/views/users_view.py`, `supabase/migrations/**`
  - **Details:** Let Admin invite verified company-domain users through a Supabase Edge Function, manage existing staff role/rule-approval/active state, and grant or revoke client file access. Require task handover before deactivation, protect the last active Admin, and audit changes without placing service-role credentials in the desktop app.
  - **Done When:** Local service/UI tests and SQL/Edge Function structural checks pass. A deployed function can invite staff through Supabase Auth, the Admin UI can change roles and memberships through guarded RPCs, and inactive staff lose RLS access. Function secrets, invite delivery, migration, and live RLS behavior remain pending owner-project setup.
  - **Commit:** `feat(admin): manage staff roles and client access`

---

## 9. Proposed Drive Link Gate and Workspace Expansion (M14)

**Phase 1 is approved by the owner.** Phase 2 is underway with `#bill`, one task at a time. Each capability needs runnable code, numbered SQL where needed, n8n JSON where needed, unit/integration/UI regressions, and live owner-project results before it is called fully working. M14-T1 through M14-T4 have local implementation work and tests; their live Supabase/Drive/Gmail/n8n validation remains pending owner credentials and a dedicated test project/mailbox.

### 9.1 Unfinished or Untested Work Affecting Drive Link Gate

- `M12-T7`: Desktop submission now uploads each private source and applicable OCR page image, and migration `0019` links document, pages, fields, findings, and submission data in one RPC. Ticket Review can reopen the source and add a verified-field round through the shared deterministic service. Migration `0024` adds worker evidence staging and atomic attachment. Database, storage, and RLS behavior remains untested without the owner project.
- `M12-T9`/`M13-T10`: Desktop corrected-file and verified-field submissions now append to the same non-final ticket and mark finding diffs. Migration `0019` locks the ticket, rejects final states, and writes the round atomically. Owner-project SQL and concurrency validation remain pending.
- `M13-T1`: Local Check File accepts `.xlsx`, PDF, DOCX, and supported image scans. Scanned pages use shared OCR and deterministic `#bill` rules; low-confidence fields can be reviewed and rechecked locally, and O5 adds a searchable text layer. Migration `0027` persists source-backed Unrouted submissions for client/gate routing. PDF/A conversion/conformance remains open. Tesseract is not installed in this workspace, so OCR was exercised with a test double only.
- `M13-T3`: DriveService resolves canonical links, checks client-folder ancestry, pins revisions, and verifies downloads. Ticket Review compares the stored revision/MD5 with current metadata; Check File can upload O2–O6 into a private selected-client `GateOutput` folder; migration `0028` adds a protected Drive audit RPC. Live OAuth/Drive ACL, RPC/RLS, and shared-drive tests remain open.
- `M13-T12`: The Admin Staff & Access screen, profile/client access RPCs, and company-domain invite Edge Function now exist locally. Configure `AUDITOR_COMPANY_EMAIL_DOMAIN`, deploy the function, and verify invite delivery, deactivation handover, and role RLS with the owner project.
- `M12-T10`: Migration `0020` now seeds the current matrix and builds a locked ordered plan for each passing round. Ticket Review displays each step and exposes approval only to the next required role. Existing YAML thresholds remain subject to owner confirmation; the migration, RLS, and concurrent approval path still need owner-project validation.
- `M11-T2`: No live Supabase URL/anon key was supplied, so migrations, RLS, realtime, request leases, and authenticated client visibility are untested.
- `M13-T7`/M14-T4: the `#bill` Gmail intake and threaded-reply JSON definitions now exist with local structural checks. The Gmail credential, company authentication-header behavior, Supabase RPCs, retry behavior, and real threaded replies remain untested until a dedicated test mailbox and Supabase project are available. `drive_intake.json` is still a separate starter template.
- The app has an async authenticated Realtime adapter on a background asyncio thread and manual Refresh fallback. Publication membership, role visibility, reconnect behavior, and actual delivery have not been verified in an owner project.

These dependencies are explicit in M14-T1 through M14-T6. No `service_role`, mailbox password, or Google service credential may enter the staff `.exe`.

### 9.2 Drive Link Gate — `#bill` First

- [ ] **M14-T1: Add Idempotent Drive Intake Requests for `#bill`** *(local code and tests implemented; live Supabase validation pending)*
  - **Owner:** Core / DB + Services
  - **Depends On:** Owner approval, `M11-T2`, `M12-T7`, `M12-T9`, `M13-T1`, `M13-T3`, `M13-T10`
  - **Files:** `src/auditro/data/{dtos.py,repositories/**}`, `src/auditro/services/intake_service.py`, `supabase/migrations/0010_drive_gate_intake_requests.sql`
  - **Details:** Define app/email intake identity, unique request keys, channel/message ID, actor/client/gate/link reference, pinned metadata, status, lease, attempts, safe result code, reply payload, and ticket/round references. Add atomic create/claim/complete RPCs with RLS and activity audit.
  - **Done When:** The same request key can be retried without duplicate rows, only an authorized worker can claim a pending request, and app/email requests have typed states for processing, NeedsVerification, ready for senior review, and safe failure.
  - **Commit:** `feat(intake): add idempotent Drive gate requests`

- [ ] **M14-T2: Verify Staff, Client, and Drive File Authorization** *(local code and tests implemented; live Supabase validation pending)*
  - **Owner:** Core / Services + Drive
  - **Depends On:** `M14-T1`, `M13-T3`, `M13-T12`
  - **Files:** `src/auditro/services/{intake_service.py,drive_service.py}`, `src/auditro/data/repositories/intake_repo.py`, `supabase/migrations/0011_drive_gate_authorization.sql`, `tests/unit/test_drive_service.py`, `tests/integration/test_intake_rpc.py`
  - **Details:** Accept only canonical Google Drive/Docs links; require active exact company-email profile match, client membership, requested client-code match, and Drive parent-chain match under the configured Shared Drive folder. Pin file metadata and return non-disclosing errors.
  - **Done When:** Forged/unknown/inactive senders, wrong client/folder, invalid link, denied access, unsupported MIME, unsafe file, and stale/missing revision cases are rejected or held without exposing other-client data.
  - **Commit:** `feat(drive): validate Drive link identity and access`

- [ ] **M14-T3: Process `#bill` Requests in the Headless Python Worker** *(local worker, deterministic check, source/OCR evidence staging, and tests implemented; live Supabase/Drive validation pending)*
  - **Owner:** Core / Worker + Pipeline
  - **Depends On:** `M14-T1`, `M14-T2`, `M12-T7`, `M13-T1`, `M13-T10`
  - **Files:** `src/auditro/worker/**`, `src/auditro/services/{intake_service.py,ticket_service.py}`, `src/auditro/data/{dtos.py,repositories/**}`, `supabase/migrations/0012_drive_gate_worker.sql`, `tests/{unit/test_gate_worker.py,integration/test_intake_rpc.py}`, `documents/{TRD.md,OPERATIONS.md,DRIVE_INTEGRATION.md}`
  - **Details:** Add a headless worker supervised on the automation PC. It claims a leased request, rechecks authorization, pins and downloads the Drive revision, verifies the local checksum, calls the existing `TicketService` and rules, creates round 1 or appends a corrected-file round, persists findings and safe reply text, and releases/retries the lease. Ticket persistence is atomic and bound to the authorized request actor/client. No n8n Execute Command and no second rule implementation. The shared `TicketService` now accepts XLSX, PDF, DOCX, and image bills; worker persistence of low-confidence OCR evidence and corrections remains dependent on M12-T7.
  - **Done When:** Local worker tests and all existing regression tests pass; configured Supabase integration proves retry/replay idempotency, a corrected revision makes a new round on the same non-final ticket, low-confidence evidence lands in NeedsVerification, and a passing result remains ReadyForApproval until a senior approves it. Live checks remain pending until the owner runs them against a dedicated Supabase test project and reports results.
  - **Commit:** `feat(worker): process Drive gate intake requests`

- [ ] **M14-T4: Add Verified n8n Mail Intake and Threaded Reply** *(local workflow definitions and structural checks implemented; live validation pending)*
  - **Owner:** Automation + Core / DB
  - **Depends On:** `M14-T1`, `M14-T2`, `M14-T3`, `M13-T7`
  - **Files:** `n8n/{mail_intake.json,threaded_reply.json}`, `n8n/README.md`, `supabase/migrations/0013_drive_gate_mail_delivery.sql`, `tests/{unit/test_n8n_drive_gate_workflows.py,integration/test_intake_rpc.py}`, `documents/{TRD.md,DRIVE_INTEGRATION.md,OPERATIONS.md}`
  - **Details:** Support `#bill client:<CODE>` first; parse one Drive link, RFC Message-ID and Gmail thread IDs; require the first Gmail `Authentication-Results` header to show Google-authserv-id, DMARC pass for the configured company domain, and matching passing SPF or DKIM identity. Create an idempotent request and bind immutable Gmail metadata. Deliver worker reply text through a leased Supabase outbox and Gmail Thread Reply. Stable markers let retries detect an already-sent result or malformed-request correction. Unauthenticated messages are marked read without replying to avoid backscatter; authenticated malformed requests receive a safe correction. No mail body, client file, or gate finding is sent to n8n execution history.
  - **Done When:** Local JSON/JavaScript checks and Python structural tests pass; live Supabase verifies request binding, one outbox claim, and idempotent completion; n8n imports the workflows with assigned private credentials; authenticated mail creates one request and one reply in the original thread across retry; malformed authenticated mail receives a safe correction; unauthenticated mail is not replied to; no Execute Command, client file download, or gate decision runs inside n8n. Live checks remain pending until the owner provides a dedicated test project and mailbox.
  - **Commit:** `feat(automation): add Drive gate mail intake and reply`

- [ ] **M14-T5: Add Desktop Drive Link Check for `#bill`** *(local Settings OAuth PKCE, client-scoped Drive link checks, shared #bill evaluation, OCR verification handoff, and ticket/source persistence are implemented; live Supabase/Drive validation remains open)*
  - **Owner:** Core / Services + Desktop UI
  - **Depends On:** `M14-T1`, `M14-T2`, `M14-T3`, `M12-T7`, `M13-T3`
  - **Files:** `src/auditro/ui/views/{check_file_view.py,tickets_view.py,verify_view.py}`, `src/auditro/services/{intake_service.py,ticket_service.py}`
  - **Details:** Settings reads the public Google OAuth client ID and redirect URI from `.env`, then links the signed-in staff member with a loopback PKCE callback; refresh tokens stay in Windows Credential Manager. Check File accepts a pasted link and selected client, verifies the Drive parent chain, downloads a pinned supported revision in a worker, and runs the shared `#bill` engine. Ticket submission stores the source, revision identifiers, OCR pages, extracted fields, and findings atomically through migration `0019`. Migration `0024` adds worker source/OCR persistence. M13-T3 adds changed-revision review, GateOutput upload, and the Drive audit RPC in `0028`; live Drive/Supabase validation remains open.
  - **Done When:** The local link check uses the same `#bill` engine, displays pass/fail/NeedsVerification findings, and cannot cross client folders; source/review rounds and worker evidence are persisted locally through the RPC contracts. Live Supabase/Drive validation is still required for full acceptance.
  - **Commit:** `feat(ui): add Drive link gate checking`

- [ ] **M14-T6: Verify Drive Gate End-to-end and Preserve Existing Workflows**
  - **Owner:** Core / QA + Automation
  - **Depends On:** `M14-T1` through `M14-T5`, `M11-T2`
  - **Files:** `tests/{unit,integration,ui,golden}/`, `n8n/**`, `documents/OPERATIONS.md`
  - **Details:** Add repeat-request, sender spoof, inactive user, wrong folder/client, denied Drive, unsupported/corrupt source, OCR verification, same-ticket resubmission, approval separation, threaded reply, and worker retry coverage. Include regression coverage for task claims, atomic submission, review actions, history, activity filters, and client edits.
  - **Done When:** Required local tests and owner-run Supabase/Drive/mail/Windows worker commands pass and are recorded. Do not mark live behavior complete before the owner returns those results.
  - **Commit:** `test(intake): verify Drive gate and existing workflows`

### 9.3 Additional M14 Workspace Features

- [ ] **M14-T7: Add BS Compliance Deadline Calendar** *(manual BS deadline entry, RLS/RPC migration, due-state service, and light desktop calendar are implemented locally; live Supabase, approved firm source data, and task/ticket-linked completion remain open)*
  - **Owner:** Core / Services + Desktop UI + Core / DB
  - **Depends On:** `M11-T2`, `M13-T12`
  - **Files:** `src/auditro/data/{dtos.py,repositories/**}`, `src/auditro/services/**`, `src/auditro/ui/views/compliance_calendar_view.py`, `supabase/migrations/**`
  - **Details:** Store one explicit client VAT/TDS/payroll obligation and due date per BS period. Only Partner/Admin can add a date, and the entry requires a firm-approved source note. The UI shows Due Soon within seven days, Due, Overdue, or Done. A manager override requires a reason and writes an activity event. No tax schedule or holiday is derived by Auditro.
  - **Done When:** Authorized staff see configured client obligations in BS, with an approved task/ticket completion link or an audited manager override, and no unconfirmed due date is active. Migration `0015_compliance_deadlines.sql` and local unit/UI checks exist; live RLS/RPC validation and confirmed firm dates remain pending.
  - **Commit:** `feat(calendar): add compliance deadline tracking`

- [ ] **M14-T8: Add Pending Client Document Requests and Reminder Drafts** *(RLS/RPC migration, typed service, client document screen, receipt/waive/cancel lifecycle, and copyable reminder drafts are implemented locally; live Supabase and configured mail sending remain open)*
  - **Owner:** Core / Services + Desktop UI + Core / DB
  - **Depends On:** `M11-T2`, `M13-T3`, `M14-T7`
  - **Files:** `src/auditro/data/{dtos.py,repositories/**}`, `src/auditro/services/**`, `src/auditro/ui/views/document_requests_view.py`, `supabase/migrations/**`
  - **Details:** Migration `0016_client_document_requests.sql` stores requested document kind, client/BS period, request and due dates, owner, status, draft text, and optional task/ticket links. Staff can mark a waiting request received, waived, or cancelled; waiving/cancelling requires a reason. The screen copies a reminder draft for the configured company mail workflow and never sends automatically.
  - **Done When:** Staff can maintain the request lifecycle and prepare a clear reminder; sending requires an explicit user action through configured mail, and all changes are audited. Local service/UI tests pass; live Supabase RLS/RPC and company-mail validation remain pending.
  - **Commit:** `feat(documents): track pending client documents`

- [ ] **M14-T9: Add 50-file Batch Bill Checking and Duplicate Detection** *(local batch service/UI, progress, per-file errors, within-batch hash/invoice duplicates, and released-history checks are implemented; owner-project submit validation remains open)*
  - **Owner:** Pipeline + Services + Desktop UI
  - **Depends On:** `M13-T1`, `M14-T2`, `M14-T3`
  - **Files:** `src/auditro/pipeline/**`, `src/auditro/services/**`, `src/auditro/ui/views/batch_check_view.py`, `supabase/migrations/**`
  - **Details:** Run up to 50 selected bills through shared file safety, OCR, `#bill`, and released-history services. Display per-file progress/results and hash/invoice duplicates within the batch; submit independent non-duplicate items.
  - **Done When:** One bad file cannot hide the rest, duplicates show both source rows and cannot create duplicate tickets, and user review/verification remains per file.
  - **Commit:** `feat(batch): add bulk bill checking`

- [ ] **M14-T10: Add Windows Tray Notifications** *(QSystemTrayIcon, per-user Settings toggle, safe task/ticket text, activation menu, and refresh/Realtime-event assignment/return routing are implemented locally; owner-project event delivery and Windows notification validation remain open)*
  - **Owner:** Desktop UI + Realtime
  - **Depends On:** `M11-T2`, `M12-T8`
  - **Files:** `src/auditro/ui/{app_window.py,workers.py}`, `src/auditro/ui/views/settings_view.py`, `src/auditro/data/**`
  - **Details:** Add a `QSystemTrayIcon`, per-user notification preference, open/exit menu, and click-to-open target. Daily Task and Ticket Review compare refreshed states and notify on an assignment to the current staff member or a return to the submitter. M12-T8 now supplies authenticated Realtime refresh events; manual refresh remains available after disconnects.
  - **Done When:** Tray events open the authorized target screen, refresh fallback stays useful after Realtime reconnects, notification settings are respected, and no client PII or amounts are shown. Local notification and Realtime adapter checks pass; owner-project Realtime authorization and Windows notification behavior remain pending.
  - **Commit:** `feat(ui): add desktop task and ticket notifications`

- [ ] **M14-T11: Add Daily Task Comments** *(local service, UI, RLS migration, and tests implemented; live validation pending)*
  - **Owner:** Core / Services + Desktop UI
  - **Depends On:** `M2-T2`, `M11-T2`
  - **Files:** `src/auditro/data/{dtos.py,repositories/task_repo.py}`, `src/auditro/services/task_service.py`, `src/auditro/ui/views/{daily_tasks_view.py,task_comments_dialog.py}`, `supabase/migrations/0014_daily_task_comments.sql`, `tests/{unit/test_task_comments.py,ui/test_m2_tasks_ui.py,integration/test_task_comments_rpc.py}`
  - **Details:** Add a keyboard-accessible Daily Task comments dialog backed by the existing `task_comments` table. Assignees and Admin/Manager roles can read/add comments. A server RPC writes author-attributed rows and append-only activity events; authenticated clients receive select-only table access, so comments cannot be edited/deleted directly. Activity summaries never include the comment body.
  - **Done When:** Local service/UI tests pass; the assigned user can read/post, an unauthorized user is blocked by RLS/RPC guards, comments appear in KTM timestamps with escaped text, the activity log records the add action without comment content, and direct update/delete calls fail. Live Supabase verification remains pending until the owner applies migration `0014` in a dedicated test project.
  - **Commit:** `feat(tasks): add audited task comments`

- [ ] **M14-T12: Add Global Search (`Ctrl+K`)** *(debounced desktop command palette, RLS-backed repository queries, typed client/ticket/invoice/PAN results, and navigation are implemented locally; owner-project RLS and data-shape validation remain open)*
  - **Owner:** Core / Services + Desktop UI
  - **Depends On:** `M11-T2`, `M13-T12`
  - **Files:** `src/auditro/services/**`, `src/auditro/data/repositories/**`, `src/auditro/ui/app_window.py`, `src/auditro/ui/views/**`
  - **Details:** A debounced Ctrl+K dialog searches authorized client code/name/PAN, ticket number, and saved submission invoice number through the authenticated Supabase client. It routes client results to the selected client and ticket/invoice results to Ticket Review. Search text is not written to logs.
  - **Done When:** `Ctrl+K` opens from every screen, results are typed, useful, navigable, RLS-scoped, and client/PAN search input is not logged. Local service/UI checks pass; the query shapes and RLS behavior require owner-project validation.
  - **Commit:** `feat(search): add global workspace search`

- [x] **M14-T13: Add Scanner Watch Folder** *(local Settings path, QFileSystemWatcher debounce, stable-file safety check, SHA-256 de-duplication, and UI regression are complete)*
  - **Owner:** Desktop UI + Pipeline
  - **Depends On:** `M13-T1`
  - **Files:** `src/auditro/ui/views/{check_file_view.py,settings_view.py}`, `src/auditro/ui/workers.py`, `src/auditro/pipeline/**`
  - **Details:** Watch a user-selected scan folder with `QFileSystemWatcher`, debounce partial writes, safety-check supported files, and add stable files to Check File or Batch without n8n.
  - **Done When:** A new stable scan appears once, processing stays off the UI thread, duplicate events are ignored, and arrival never submits or approves work. Unit and UI checks pass.
  - **Commit:** `feat(ocr): add scanner watch folder`

- [ ] **M14-T14: Add Daily Task Time Tracking** *(typed timer service/repository, atomic start/pause/resume/stop RPC migration, and Daily Task timer controls with estimate display are implemented locally; live RLS/RPC and report aggregation validation remain open)*
  - **Owner:** Core / Services + Desktop UI + Core / DB
  - **Depends On:** `M11-T2`, `M12-T1`
  - **Files:** `src/auditro/data/{dtos.py,repositories/**}`, `src/auditro/services/task_service.py`, `src/auditro/ui/views/daily_tasks_view.py`, `supabase/migrations/**`
  - **Details:** Migration `0017_daily_task_time_tracking.sql` stores server-timestamped timer sessions and uses RPCs for start/pause/resume/stop. A partial unique index prevents one staff member from running two timers. Daily Tasks shows logged minutes beside the Master Task estimate; only the current assignee controls their timer. Each transition writes a safe activity event.
  - **Done When:** A user cannot run two active timers, task ownership/status guards are enforced in RPCs, and actual vs estimate values are accurate and auditable. Local service/UI tests pass; live Supabase and report-level aggregation remain pending.
  - **Commit:** `feat(tasks): add task time tracking`

- [ ] **M14-T15: Add Atomic Leave Handover for Open Tasks** *(Admin preview, per-task replacement selection, reason capture, and row-locking bulk RPC migration are implemented locally; owner-project concurrency and RLS validation remain open)*
  - **Owner:** Core / Services + Desktop UI + Core / DB
  - **Depends On:** `M12-T2`, `M13-T12`, `M11-T2`
  - **Files:** `src/auditro/data/{dtos.py,repositories/task_repo.py}`, `src/auditro/services/task_service.py`, `src/auditro/ui/views/daily_tasks_view.py`, `supabase/migrations/**`
  - **Details:** Admin previews all active non-final tasks across dates for one staff member, chooses a replacement per task, and runs migration `0018_atomic_leave_handover.sql` through one row-locking RPC with a required reason. The RPC validates every mapping before changing any row and writes safe per-task activity events.
  - **Done When:** Eligible non-final tasks reassign without a visible unowned/double-owned window, final tasks are untouched, failed validation changes nothing, and every reassignment is audited. Local service checks pass; live SQL concurrency/RLS checks remain pending.
  - **Commit:** `feat(tasks): add atomic leave handover`
