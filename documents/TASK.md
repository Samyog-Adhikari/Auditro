# TASK.md — Quality Review Gate (`gate`) Implementation Plan

> **Purpose:** Single source of truth for building **Quality Review Gate** (`v0.2` modular monolith) step by step, milestone by milestone (`M0` → `M10`), with a strict **Backend (ChatGPT)** vs **Frontend (Antigravity)** ownership boundary and frozen interface contracts so both sides integrate with **zero conflicts**.
>
> **Canonical Sources:** [documents/README.md](documents/README.md), [documents/PRD.md](documents/PRD.md), [documents/ARCHITECTURE.md](documents/ARCHITECTURE.md), [documents/TRD.md](documents/TRD.md), [documents/RULES.md](documents/RULES.md), [documents/OCR_PIPELINE.md](documents/OCR_PIPELINE.md), [documents/DRIVE_INTEGRATION.md](documents/DRIVE_INTEGRATION.md), [documents/HISTORY_REFERENCE.md](documents/HISTORY_REFERENCE.md), [documents/OPERATIONS.md](documents/OPERATIONS.md), [documents/CONVENTIONS.md](documents/CONVENTIONS.md), [documents/GITHUB.md](documents/GITHUB.md).

---

## 1. How to Execute This Plan (Backend in ChatGPT, Frontend in Antigravity)

1. **Work strictly milestone by milestone (`M0` → `M10`).** Do not start the next milestone until the current milestone meets its **"Done When"** gate ([CONVENTIONS.md §11](documents/CONVENTIONS.md)). *(Exception: `M3 OCR Spike` starts early and runs in parallel with `M1` and `M2` per [README.md](documents/README.md).)*
2. **Work one Task ID at a time** (e.g., `M1-T2`). Every prompt to ChatGPT or Antigravity must name the exact **Task ID**, **Owned Files**, and **Doc Sections**.
3. **Never cross the ownership boundary (§2).**
   - ChatGPT produces **only Backend files** (Python domain logic, DB/migrations, Celery tasks, OCR/Drive/Mail workers, `/api/v1/*` JSON endpoints, and thin dashboard route handlers + typed view-model contracts).
   - Antigravity produces **only Frontend files** (`src/gate/dashboard/templates/**`, `src/gate/dashboard/static/**`, and minimal HTMX/CSS/JS interactions) using the frozen contracts in §3.
   - If a Backend endpoint or Jinja context field is missing or needs adjustment, **update §3 of `TASK.md` first**, then implement the Backend side before the Frontend side consumes it.
4. **Why Frontend is intentionally lean:** Over 80% of this product is headless automation (IMAP/SMTP polling, Google Drive `changes.list` polling, ClamAV scanning, sandboxed Tesseract OCR, deterministic YAML rule engine, history statistics, O1–O6 PDF/XLSX generation). Per [ARCHITECTURE.md ADR #6](documents/ARCHITECTURE.md) and [TRD.md §1](documents/TRD.md), the UI is **server-rendered Jinja2 + HTMX + Pico CSS (or Tailwind CLI)** with **no SPA / no Node build chain**, focused on 8 operational surfaces (§3.2).
5. **Non-negotiables on every task ([CONVENTIONS.md §1](documents/CONVENTIONS.md)):**
   - **No Docker anywhere in the process (Owner Directive Override).** Never create `Dockerfile*`, `docker-compose.yml`, or container-based dev/CI/deploy steps. Run everything natively with `uv` (Python 3.12 virtual environment), local PostgreSQL 16, local Redis 7, native Gunicorn/WSGI (`web`), native Celery processes (`worker`, `ocr-worker`, `beat`), local Tesseract 5 + LibreOffice + ClamAV, Caddy/Nginx reverse proxy, and OS service units (`systemd` / Task Scheduler / `honcho`).
   - **No generative AI / no external AI or OCR APIs.** Local Tesseract 5 only.
   - **Money is `Decimal` (`NUMERIC(18,2)`), never `float`.** Serialize money as strings in JSON (`"1560.00"`).
   - **No `eval`, `exec`, `pickle`, or `yaml.load`.** Always `yaml.safe_load` + Pydantic v2.
   - **Pure `rules/` engine.** Zero DB, network, file, or clock access inside `src/gate/rules/`.
   - **Every state change goes through `tickets/state_machine.py`** and writes an `audit_log` entry in the same DB transaction (`SELECT ... FOR UPDATE` on ticket row).
   - **No client PII, PAN, names, amounts, or file contents in logs** (IDs, codes, `correlation_id` only).
   - **Drive ACL checked at every step (`AC-1`..`AC-12`).** Role grants actions; Drive grants visibility.
   - **Commit rules ([GITHUB.md](documents/GITHUB.md)):** `type(scope): imperative summary` (≤72 chars, no trailing period), stage specific files only (`git add <files>`), never mix types, never commit `.env` or secrets.

---

## 2. Strict File & Module Ownership Matrix (Zero-Conflict Boundary)

| Path / Layer | Owner | Rules to Prevent Conflicts |
|---|---|---|
| `pyproject.toml`, `uv.lock`, `.env.example`, `alembic.ini`, `Caddyfile`, `scripts/services/**`, `deploy/**`, `.github/workflows/*` | **Backend (ChatGPT)** | Only ChatGPT edits dependencies/infra. **No Dockerfiles or compose files.** Frontend uses vendored static Pico CSS + HTMX (zero `package.json`/Node). |
| `migrations/**` | **Backend (ChatGPT)** | All schema changes via Alembic migrations (`up` and `down` tested). |
| `src/gate/__init__.py`, `config.py`, `extensions.py` | **Backend (ChatGPT)** | Registers `api_bp`, `auth_bp`, `dashboard_bp`, CSRF (`Flask-WTF`), `Flask-Login`, `Flask-Limiter`, `Spectree`. |
| `src/gate/api/**` | **Backend (ChatGPT)** | Owns all `/api/v1/*` JSON endpoints, Pydantic v2 schemas, Spectree OpenAPI (`/apidocs`), and global error handler. |
| `src/gate/auth/**`, `clients/**`, `tickets/**`, `approvals/**`, `mailio/**`, `ingest/**`, `drive/**`, `safety/**`, `ocr/**`, `extract/**`, `history/**`, `outputs/**`, `rules/**`, `notify/**`, `audit/**`, `reports/**`, `tasks/**`, `utils/**` | **Backend (ChatGPT)** | Strictly respects dependency direction in [ARCHITECTURE.md §4](documents/ARCHITECTURE.md): lower modules never import higher ones. |
| `src/gate/dashboard/contracts.py`, `src/gate/dashboard/routes.py` | **Backend (ChatGPT)** | Thin Flask blueprint routes enforcing `@login_required`, `@requires_role`, Drive ACL (`AC-2`), and CSRF; passes **exact frozen context dicts (§3.3)** to Jinja2 templates. During `M0`/`M1` before Frontend runs, routes may return minimal stub HTML or `render_template` only if stub templates don't overwrite Frontend work. |
| `src/gate/dashboard/templates/**` | **Frontend (Antigravity)** | **100% owned by Antigravity.** HTML, Jinja2 blocks/macros, HTMX attributes (`hx-get`, `hx-post`, `hx-target`, `hx-swap`), forms, accessibility. Must **only** reference frozen context keys in §3.3 and frozen endpoints in §3.1/§3.2. |
| `src/gate/dashboard/static/**` | **Frontend (Antigravity)** | **100% owned by Antigravity.** `vendor/htmx.min.js`, `vendor/pico.min.css` (or compiled `app.css`), `css/custom.css`, `js/csrf.js` (injects `X-CSRFToken` into all HTMX & `fetch` calls), `js/verify_overlay.js` (canvas/SVG bounding-box inspector for `NeedsVerification`). |
| `rules/**`, `templates_xlsx/**` | **Backend (ChatGPT) + Seniors** | YAML rules (`fy_2083_84.yaml`, `bill/ruleset.yaml`, `approval_matrix.yaml`) and official Excel templates. |
| `tests/unit/**`, `tests/integration/**`, `tests/golden/**`, `tests/fixtures/**` | **Backend (ChatGPT)** | Backend unit, golden, property (`hypothesis`), API, OCR corpus, and worker tests. |
| `tests/ui/**` (optional Playwright/HTML smoke tests) | **Frontend (Antigravity)** | Template rendering checks, CSRF presence, HTMX partial responses, verification UI DOM tests. |

> **Golden Rule for Zero Conflict:** ChatGPT **never** edits `templates/**` or `static/**` once created; Antigravity **never** edits Python files outside `tests/ui/**` (unless explicitly asked to add a missing UI route in `dashboard/routes.py` after updating §3).

---

## 3. Shared Contracts (Frozen Interface Between Backend & Frontend)

### 3.1 Cross-Cutting API & Browser Rules

1. **Auth & Session:**
   - Primary login: Google Workspace OIDC (`Authlib`) restricted to `GOOGLE_WORKSPACE_DOMAIN`, mapped to `users.google_email` / `users.google_sub`.
   - Break-glass local admin login: email + Argon2id password + mandatory TOTP 2FA (`pyotp`).
   - Session cookie: `HttpOnly`, `Secure` (in `prod`), `SameSite=Lax`.
2. **CSRF Protection:**
   - Backend sets Flask-WTF CSRF token and exposes `{{ csrf_token() }}` in Jinja2 + sets `<meta name="csrf-token" content="{{ csrf_token() }}">` in `base.html`.
   - Frontend `static/js/csrf.js` attaches `X-CSRFToken` on every `htmx:configRequest` event and every `fetch()` mutation (`POST`, `PUT`, `PATCH`, `DELETE`). All HTML `<form method="post">` include `<input type="hidden" name="csrf_token" value="{{ csrf_token() }}">`.
3. **Standard JSON Error Envelope ([TRD.md §9](documents/TRD.md)):**
   ```json
   {
     "error": {
       "code": "TICKET_STATE_INVALID",
       "message": "Ticket is already approved.",
       "correlation_id": "req-9f3c..."
     }
   }
   ```
   - HTMX requests (`HX-Request: true` header) that hit `4xx`/`5xx` should return either a clean HTML error partial (`partials/alert_error.html`) on browser/HTMX routes OR standard JSON error on `/api/v1/*` which `static/js/csrf.js` / HTMX `response-targets` displays in `#toast-region`.
4. **Data Formatting Rules:**
   - **Money:** `string` with 2 decimal places in JSON (e.g. `"1560.00"`), never JSON float.
   - **Dates:** Store UTC ISO-8601 (`"2026-12-18T00:30:00Z"`). Backend provides Jinja filters `format_ktm(dt)` (`Asia/Kathmandu`) and `format_bs(date_ad_or_bs)` (`YYYY-MM-DD BS`).
   - **Roles:** `junior`, `senior`, `manager`, `partner`, `admin`, plus boolean flag `can_approve_rules`.
5. **Drive Access Control (`AC-2`, `AC-12`):**
   - Every ticket/document/history/output endpoint checks **both** Gate role AND the current user's Google Drive access to `client.drive_folder_id`. On denial, return `403` (`DRIVE_ACCESS_DENIED`), log to `drive_access_log` & `audit_log`, and Frontend renders a clear access-denied state without leaking file metadata or Drive links.

---

### 3.2 Complete REST API Contract (`/api/v1`) — Owned by Backend, Consumed by Frontend

All endpoints listed in [TRD.md §9](documents/TRD.md) plus required supporting endpoints identified from [PRD.md](documents/PRD.md), [OCR_PIPELINE.md](documents/OCR_PIPELINE.md), and [HISTORY_REFERENCE.md](documents/HISTORY_REFERENCE.md):

| Method & Path | Purpose | Min Role + ACL | Request / Query | Response Shape (Key Fields) |
|---|---|---|---|---|
| `GET /api/v1/health` | Liveness check | Public (LAN/VPN) | — | `{ "status": "ok" }` |
| `GET /api/v1/ready` | Readiness (DB, Redis, queues, ClamAV) | Public (LAN/VPN) | — | `{ "status": "ready", "checks": { "db": true, "redis": true, "clamav": true } }` |
| `GET /api/v1/system/status` | Poller, OCR & Drive health for UI banner | Any logged-in user | — | `{ "drive": "ok|degraded|down", "mail": "ok|degraded|down", "ocr": "ok|degraded|down", "banners": [{ "component", "level", "message", "since" }] }` |
| `GET /api/v1/auth/me` | Current user & permissions *(added for UI)* | Any logged-in user | — | `{ "id", "email", "full_name", "role", "can_approve_rules" }` |
| `GET /api/v1/tickets` | List tickets (`junior` sees own; `senior+` sees Drive-accessible) | All | `?status=&gate=&client_id=&submitter_id=&date_from=&date_to=&q=&page=1&per_page=25` | `{ "items": [{ "id", "ticket_no", "gate", "client_code", "client_name", "status", "current_round", "origin", "submitter_name", "opened_at", "updated_at", "blockers", "majors" }], "total", "page", "per_page" }` |
| `GET /api/v1/tickets/{id}` | Full ticket detail | All w/ Drive ACL | — | `{ "ticket": {...}, "client": {...}, "rounds": [...], "latest_findings": [...], "documents": [...], "outputs": [...], "approvals": [...], "ocr_edits_summary": [...] }` |
| `GET /api/v1/tickets/{id}/rounds/{n}` | Specific round + findings + round diff | All w/ Drive ACL | — | `{ "round": {...}, "submission": {...}, "findings": [{ "id", "rule_id", "severity", "message", "fix_hint", "location", "wiki_ref", "status_vs_previous", "evidence_confidence", "evidence", "references", "waiver" }] }` |
| `POST /api/v1/tickets/{id}/approve` | Approve current step | `senior+` w/ Drive ACL, not submitter | `{ "comment": "optional string" }` | `{ "status": "Approved|AwaitingFinalApproval", "approvals": [...] }` |
| `POST /api/v1/tickets/{id}/return` | Return ticket to junior with comment | `senior+` w/ Drive ACL | `{ "comment": "required non-empty string" }` | `{ "status": "ReturnedBySenior" }` |
| `POST /api/v1/tickets/{id}/release` | Mark Approved ticket released to client | `junior` (own) / `senior+` w/ ACL | `{ "note": "optional" }` | `{ "status": "Released" }` |
| `POST /api/v1/tickets/{id}/cancel` | Cancel Returned/Unrouted ticket | Submitter / `senior+` w/ ACL | `{ "reason": "optional" }` | `{ "status": "Cancelled" }` |
| `POST /api/v1/tickets/{id}/route` | Pick gate for `Unrouted` ticket | Submitter / `senior+` w/ ACL | `{ "gate": "bill|vat|..." , "client_code": "optional" }` | `{ "status": "Ingesting", "gate": "bill" }` |
| `POST /api/v1/tickets/{id}/requeue` | Requeue ticket stuck in `Error` *(from state machine)* | `admin` | `{ "note": "optional" }` | `{ "status": "AutoChecking" }` |
| `GET /api/v1/tickets/{id}/documents` | Pinned files, capture type, OCR status, `source_changed` | All w/ Drive ACL | — | `{ "documents": [{ "id", "filename", "capture_type", "pages", "drive_file_id", "drive_revision_id", "sha256", "source_changed", "ocr_status" }] }` |
| `GET /api/v1/tickets/{id}/documents/{doc_id}/pages/{page_no}/image` | Serve rasterized working-copy page PNG for Verification UI *(added for UI)* | Submitter / `senior+` w/ Drive ACL | — | Binary `image/png` (Drive ACL enforced, no-store cache) |
| `GET /api/v1/tickets/{id}/verification` | Fields needing verification + page boxes | Submitter / `senior+` w/ Drive ACL | — | `{ "ticket_no", "status", "documents": [{ "id", "filename", "pages" }], "fields": [{ "id", "field", "label", "field_type", "value_ocr", "value_final", "page_no", "bbox": [x1,y1,x2,y2], "ocr_conf", "confidence", "status", "document_id" }] }` |
| `PUT /api/v1/tickets/{id}/verification` | Submit confirmed/corrected field values (audited) | Submitter / `senior+` w/ Drive ACL | `{ "corrections": [{ "extracted_field_id", "value_final", "confirmed": true }] }` | `{ "status": "AutoChecking", "updated_count": N }` |
| `POST /api/v1/findings/{id}/waive` | Accept exception on history Major/Minor/Info finding | `senior+` w/ Drive ACL | `{ "reason": "required string", "expires_at": "YYYY-MM-DD or null" }` | `{ "exception_id", "status": "active" }` |
| `GET /api/v1/history/{client_id}/{key}` | History evidence records for finding | All w/ Drive ACL | — | `{ "facts": [{ "id", "date_bs", "amount", "key", "source_ticket_no", "drive_url", "trust" }] }` |
| `GET /api/v1/waivers` | List active/expired waivers for review *(added for UI)* | `senior+` | `?client_id=&status=active|expired` | `{ "items": [...] }` |
| `GET /api/v1/clients` | List active/all clients (filtered by Drive ACL or senior+) | `senior+` | `?active=true&q=` | `{ "items": [...] }` |
| `POST /api/v1/clients` | Create client master + Drive IDs | `senior+` | `ClientCreateSchema` | `{ "client": {...} }` |
| `PATCH /api/v1/clients/{id}` | Update client master (audit logged) | `senior+` | `ClientUpdateSchema` | `{ "client": {...} }` |
| `GET /api/v1/clients/{id}/services` / `POST` / `PATCH` | Manage client service catalogue *(added for UI)* | `senior+` | `ServiceItemSchema` | `{ "items": [...] }` |
| `GET /api/v1/rules/{gate}` | Active & draft rule set versions | `senior+` | — | `{ "gate", "versions": [{ "version", "status", "git_commit", "effective_from_bs", "approved_by", "approved_at", "rules_count" }], "rules": [...] }` |
| `POST /api/v1/rules/{gate}/dry-run` | Upload sample file, preview findings (no ticket) | `senior+` | `multipart/form-data` (`file`, `client_id`, `version`) | `{ "findings": [...], "submission": {...}, "extraction_warnings": [...] }` |
| `POST /api/v1/rules/{gate}/versions/{v}/approve` | Activate a draft rule version | `can_approve_rules == true` | `{ "effective_from_bs": "YYYY-MM-DD" }` | `{ "version", "status": "approved" }` |
| `GET /api/v1/profiles` / `POST /api/v1/profiles` | List / create vendor/client OCR layout profiles | `senior+` | `LayoutProfileSchema` | `{ "items": [...] }` |
| `POST /api/v1/history/backfill` & `GET /api/v1/history/backfill` | Trigger / inspect Drive `Approved/`/`Archive/` backfill & 20-record senior confirmation *(M6)* | `admin` / `senior+` | `{ "client_id", "date_from", "date_to" }` | `{ "job_id", "status", "processed", "pending_confirmation" }` |
| `GET /api/v1/reports/summary` & `GET /api/v1/reports/export.csv` | Quality & turnaround metrics + CSV download | `manager+` | `?date_from=&date_to=&gate=&client_id=&junior_id=` | `{ "first_pass_rate", "avg_rounds", "top_failed_rules": [...], "time_in_state_hours": {...}, "by_junior": [...], "by_client": [...] }` |

---

### 3.3 Frontend Surfaces & Jinja2 Route Contract (8 Operational Screens)

Frontend is served under blueprint `dashboard` (`src/gate/dashboard/routes.py` owned by Backend, templates in `src/gate/dashboard/templates/` owned by Frontend).

| # | Route | Template | Allowed Roles | Context Keys Passed to Template | Key Frontend Responsibilities |
|---|---|---|---|---|---|
| 1 | *All pages* | `base.html` + `partials/system_banner.html` | Logged-in | `current_user`, `system_status`, `csrf_token()` | Role-filtered navbar, user badge, `#toast-region`, `#system-banner` (`hx-get="/partials/system-status" hx-trigger="load, every 60s"`). |
| 2 | `GET /login`, `POST /auth/login`, `GET /auth/google`, `GET /auth/google/callback`, `GET/POST /auth/totp`, `POST /auth/logout` | `auth/login.html`, `auth/totp.html` | Public (logout: logged-in) | `google_login_enabled`, `error`, `next_url` | Primary Google Workspace Sign-In button (`/auth/google`); collapsible Break-Glass Admin form (`POST /auth/login`); TOTP 6-digit form (`POST /auth/totp`); logout form (`POST /auth/logout`). |
| 2b | `GET /partials/system-status` | `partials/system_banner.html` | Logged-in | `system_status` | HTMX partial returning degraded/down banners for Drive, Mail, and OCR pollers. |
| 3 | `GET /` & `GET /tickets` | `tickets/list.html` + `partials/ticket_table.html` | All | `tickets`, `filters`, `pagination`, `gates`, `statuses`, `clients_filter` | HTMX filter bar (status, gate, client, search) updating `#ticket-table`, severity badges (`blocker`/`major`), SLA/idle highlights, quick link to Verify if `NeedsVerification`. |
| 4 | `GET /tickets/unrouted` | `tickets/unrouted.html` | All | `unrouted_tickets`, `gates` | List of unlabelled submissions with classifier top-2 candidate scores and 1-click gate+client selector (`POST /api/v1/tickets/{id}/route`). |
| 5 | `GET /tickets/<ticket_no>` | `tickets/detail.html` + `partials/round_findings.html` | All w/ Drive ACL | `ticket`, `client`, `rounds`, `selected_round`, `findings`, `documents`, `outputs`, `approvals`, `ocr_edits`, `can_approve`, `can_waive`, `can_release` | Round tabs + round diff badges (`new`, `still_open`, `resolved`); findings grouped by severity with Wiki links & evidence refs; Senior "Edits since OCR" panel (highlighting edits that flipped a rule); pinned files (`source_changed` badge) & O1–O6 Drive links; Approve / Return / Release / Cancel / Requeue / Waive modal actions. |
| 6 | `GET /tickets/<ticket_no>/verify` | `tickets/verify.html` | Submitter, `senior+` w/ ACL | `ticket`, `documents`, `fields`, `verify_threshold`, `can_save_profile` | **Primary bespoke UI:** Split pane — Left: page image viewer (`<img>` from `/api/v1/tickets/{id}/documents/{doc_id}/pages/{page_no}/image`) with SVG overlay drawing normalized `[x1,y1,x2,y2]` boxes (color-coded: green `>=0.90`, amber `0.70-0.90`, red `<0.70`/missing) + click-field-to-highlight & page switcher; Right: editable form inputs showing `value_ocr`, confidence %, submit (`PUT /api/v1/tickets/{id}/verification`), optional "Save as layout profile" drawer (`POST /api/v1/profiles`). |
| 7 | `GET /rules` & `GET /rules/<gate>/dry-run` | `rules/list.html`, `rules/dry_run.html` | `senior+` | `gates`, `versions`, `active_ruleset`, `can_approve_rules`, `clients` | Rule set table per gate (`draft`/`approved`/`retired`), Approve Version action (`can_approve_rules` only), Dry Run file uploader (`multipart/form-data`) rendering preview findings without creating a ticket. |
| 8 | `GET /clients`, `GET /clients/<id>`, `GET /profiles` | `clients/list.html`, `clients/detail.html`, `profiles/list.html` | `senior+` | `clients`, `client`, `services`, `profiles` | Client master form (`code`, `legal_name`, `pan`, `vat_registered`, `drive_folder_id`, `risk_level`, `is_active`), inline Service Catalogue table (`client_services`), OCR Layout Profiles viewer. |
| 9 | `GET /history/waivers`, `GET /history/backfill` | `history/waivers.html`, `history/backfill.html` | `senior+` (`admin` triggers backfill) | `waivers`, `backfill_jobs`, `sample_records` | Active/expired waivers audit table; legacy backfill launcher & 20-record senior confirmation checklist. |
| 10 | `GET /reports` | `reports/index.html` | `manager+` | `summary`, `filters`, `gates`, `juniors`, `clients` | Filterable KPI cards (first-pass rate, avg rounds), most-failed rules table, time-in-state breakdown, and "Export CSV" button (`/api/v1/reports/export.csv`). |

---

## 4. Open Decisions & Cross-Document Discrepancies (Confirm Before Prod / Relevant Milestones)

Per [CONVENTIONS.md](documents/CONVENTIONS.md), **do not silently pick defaults for conflicting docs**. Surface these before the indicated milestone:

| # | Item | Source Discrepancy / Open Question | Action Required | Gate Milestone |
|---|---|---|---|---|
| 1 | **Tesseract "No AI" definition** | Tesseract 5 uses an offline LSTM recognizer ([OCR_PIPELINE.md §1](documents/OCR_PIPELINE.md)). | Partner written sign-off that local Tesseract is permitted under "no generative AI". | Before `M3` |
| 2 | **Attachment max size** | `OCR_PIPELINE.md §2` specifies **25 MB/file**; `TRD.md §3` specifies `ATTACHMENT_MAX_MB` default **15 MB**. | Confirm `15` vs `25` MB; keep configurable via `ATTACHMENT_MAX_MB` env var. | Before `M4` |
| 3 | **Dashboard auth wording** | `ARCHITECTURE.md §11` mentions password+TOTP; `DRIVE_INTEGRATION.md §2` & `TRD.md §1` specify **Google OIDC** + break-glass local admin (`Argon2id` + TOTP). | Implement Google OIDC as primary staff login + Argon2id/TOTP for break-glass admin (`M1-T4`). | `M1` |
| 4 | **Google Workspace & DWD** | Pattern A (Domain-Wide Delegation) vs Pattern B (per-user OAuth) in [DRIVE_INTEGRATION.md §5](documents/DRIVE_INTEGRATION.md). | Confirm Google Workspace Shared Drive + DWD approval from Workspace Admin. | Before `M4` |
| 5 | **OCR text retention** | Retain full OCR text on server vs extracted fields only ([DRIVE_INTEGRATION.md §13](documents/DRIVE_INTEGRATION.md)). | Partner decision for retention policy & purge job. | Before `M5` |
| 6 | **Tax & approval thresholds** | `CONFIRM` tags in `fy_2083_84.yaml` ([RULES.md §7](documents/RULES.md)) and `approval_matrix.yaml` ([RULES.md §9](documents/RULES.md)); VAT mixed-line discount policy ([RULES.md §8.3](documents/RULES.md)). | Seniors verify IRD values & sign off before enabling rules in `M9`. | Before `M9` |
| 7 | **Server hardware sizing** | `TRD.md §11` says 4 cores / 8 GB / 256 GB; `OPERATIONS.md §13` says 8 cores / 16 GB / 512 GB + second backup disk. | Measure sec/page in `M3` OCR spike to finalize server procurement. | End of `M3` |
| 8 | **No-Docker native runtime** | `ARCHITECTURE.md §3/§10`, `TRD.md §1/§15`, `OPERATIONS.md §3` assume Docker Compose; **Owner directive excludes Docker**. | Run all services natively via `uv` venv + OS services (`systemd` on prod Linux, native scripts locally) and enforce OCR isolation via dedicated OS user/permissions/subprocess limits (`PrivateNetwork=yes`, `ProtectSystem=strict` on Linux prod). | `M0`, `M3`, `M8` |

---

## 5. Milestone-by-Milestone & Task-by-Task Plan

### Milestone 0 — Skeleton & Infrastructure (`M0`)
> **Goal ([README.md](documents/README.md), No-Docker Native Override):** Native local services (`postgres`, `redis`, `clamav`, Flask `web`, Celery `worker`/`beat`) start cleanly via `uv`; CI green; `/health` and `/ready` return `200`; base frontend shell renders.

- [x] **M0-T1: Repository, Tooling & App Factory Scaffold**
  - **Owner:** Backend (ChatGPT)
  - **Depends On:** None
  - **Docs:** [TRD.md §1–3](documents/TRD.md), [CONVENTIONS.md §2–3, §12](documents/CONVENTIONS.md)
  - **Files:** `pyproject.toml`, `uv.lock`, `.env.example`, `.gitignore`, `.pre-commit-config.yaml`, `src/gate/__init__.py`, `src/gate/config.py`, `src/gate/extensions.py`, `src/gate/api/__init__.py`, `src/gate/api/health.py`, `src/gate/api/errors.py`, `src/gate/dashboard/__init__.py`, `src/gate/dashboard/routes.py`
  - **Details:**
    - Configure Python 3.12 with `uv`, `ruff` (line length 100), `mypy --strict`, `pytest`, `bandit`, `pip-audit`.
    - Pydantic v2 `Settings` in `config.py` covering all vars in `TRD.md §3`; fail-fast startup on invalid config.
    - `create_app(config)` factory registering extensions (`SQLAlchemy`, `Flask-Login`, `Flask-WTF` CSRF, `Flask-Limiter`, `Celery`, `Spectree`), `/api/v1/health`, `/api/v1/ready` (checking DB & Redis), and global JSON error handler (`{ error: { code, message, correlation_id } }`).
    - Structlog JSON logging setup with `correlation_id` middleware (strictly no PII/amounts).
  - **Done When:** `ruff check .`, `mypy --strict src/gate`, and `pytest` pass; `GET /api/v1/health` returns `200`.
  - **Commit:** `build: scaffold gate package, settings, and health endpoints`

- [x] **M0-T2: Native Services Runner, Reverse Proxy Config & CI Pipeline (No Docker)**
  - **Owner:** Backend (ChatGPT)
  - **Depends On:** `M0-T1`
  - **Docs:** [ARCHITECTURE.md §3, §10](documents/ARCHITECTURE.md), [TRD.md §15](documents/TRD.md), [OPERATIONS.md §3](documents/OPERATIONS.md)
  - **Files:** `scripts/dev_up.ps1`, `scripts/dev_up.sh`, `Procfile`, `deploy/systemd/gate-web.service`, `deploy/systemd/gate-worker.service`, `deploy/systemd/gate-beat.service`, `Caddyfile`, `.github/workflows/ci.yml`
  - **Details:**
    - **No Docker / no `Dockerfile` / no `docker-compose.yml`.**
    - Document and script native local startup (`uv run ...`) connecting to locally installed PostgreSQL 16, Redis 7, and ClamAV (`clamd`): `web` (Flask dev locally / Gunicorn on Linux prod), `worker` (Celery default/mail/drive/rules/notify queues), `beat`, plus `Caddyfile` for LAN/VPN HTTPS termination.
    - `systemd` unit files (for Ubuntu/Debian office server deployment) with `Restart=always`, encrypted working-copy directory permissions, and native process supervision.
    - CI workflow using native GitHub Actions packages/services (`postgres`, `redis`, `uv`, `ruff`, `mypy --strict`, `pytest`, `bandit`, `pip-audit`) with no Docker build step.
  - **Done When:** Local native services start cleanly, `/api/v1/ready` returns `200` against native Postgres/Redis, and CI passes on PR.
  - **Commit:** `build: add native process runner, systemd units, and ci workflow`

- [x] **M0-T3: Frontend Base Shell, Static Assets & CSRF Wiring**
  - **Owner:** Frontend (Antigravity)
  - **Depends On:** `M0-T1`
  - **Docs:** [TRD.md §1](documents/TRD.md), [CONVENTIONS.md §3](documents/CONVENTIONS.md), `TASK.md §3.1, §3.3`
  - **Files:** `src/gate/dashboard/templates/base.html`, `src/gate/dashboard/templates/partials/system_banner.html`, `src/gate/dashboard/templates/partials/alert_error.html`, `src/gate/dashboard/static/vendor/htmx.min.js`, `src/gate/dashboard/static/vendor/pico.min.css`, `src/gate/dashboard/static/css/custom.css`, `src/gate/dashboard/static/js/csrf.js`, `tests/ui/test_base_shell.py`
  - **Details:**
    - Vendor Pico CSS + HTMX locally (no external CDN dependency on LAN/air-gapped office setup, zero Node build chain).
    - `base.html`: semantic header nav (Tickets, Unrouted, Rules, Clients, History, Reports — shown conditionally by `current_user.role`), `<meta name="csrf-token">`, `#system-banner` polling `/partials/system-status`, `#toast-region`.
    - `csrf.js`: automatically injects `X-CSRFToken` on `htmx:configRequest` and global `fetch` wrapper; displays JSON/HTML errors cleanly in `#toast-region`.
  - **Done When:** Rendering any page using `base.html` passes template tests, includes CSRF meta/script, and has zero console/404 asset errors.
  - **Commit:** `feat(ui): add base layout shell, vendored htmx/pico, and csrf wiring`

---

### Milestone 1 — Domain Core, Auth, State Machine & Audit (`M1`)
> **Goal ([README.md](documents/README.md)):** A ticket moves through states via API; auth & roles enforced; every state transition writes an immutable audit entry.

- [x] **M1-T1: PostgreSQL Schema & Initial Alembic Migrations**
  - **Owner:** Backend (ChatGPT)
  - **Depends On:** `M0-T1`
  - **Docs:** [TRD.md §4](documents/TRD.md), [CONVENTIONS.md §4](documents/CONVENTIONS.md), [HISTORY_REFERENCE.md §3](documents/HISTORY_REFERENCE.md)
  - **Files:** `alembic.ini`, `migrations/env.py`, `migrations/versions/0001_initial_schema.py`, `src/gate/utils/dates_bs.py`, `src/gate/utils/money.py`, `src/gate/utils/hashing.py`, models in `auth/`, `clients/`, `tickets/`, `approvals/`, `mailio/`, `rules/`, `audit/`, `drive/`, `ocr/`, `history/`, `outputs/`
  - **Details:**
    - SQLAlchemy 2.0 typed `Mapped[]` models for all v0.2 tables: `users`, `clients`, `client_services`, `mail_messages`, `tickets`, `rounds`, `submissions`, `attachments`, `findings`, `approvals`, `rule_sets`, `documents`, `ocr_pages`, `extracted_fields`, `drive_sync_state`, `drive_access_log`, `history_facts`, `counterparties`, `exceptions`, `outputs`, `layout_profiles`, `audit_log`.
    - Enforce `NUMERIC(18,2)` for money, DB foreign keys, unique constraints (`ticket_no`, `(ticket_id, round_no)`, `mail_messages.message_id`), check constraints, and indexes from `TRD.md §4`.
    - `audit_log` DB role permissions migration: app role granted `SELECT, INSERT` only (`REVOKE UPDATE, DELETE`).
    - BS year ticket sequence helper `QG-<BS_YEAR>-<0000>`.
  - **Done When:** `alembic upgrade head` and `alembic downgrade base` succeed cleanly; `hypothesis` property tests pass for `money.py` and `dates_bs.py`.
  - **Commit:** `feat(db): add initial v0.2 schema, alembic migrations, and core utils`

- [x] **M1-T2: Append-Only Audit Logger & Ticket State Machine**
  - **Owner:** Backend (ChatGPT)
  - **Depends On:** `M1-T1`
  - **Docs:** [ARCHITECTURE.md §6](documents/ARCHITECTURE.md), [CONVENTIONS.md §4, §5](documents/CONVENTIONS.md)
  - **Files:** `src/gate/audit/service.py`, `src/gate/tickets/state_machine.py`, `src/gate/tickets/services.py`, `tests/unit/test_state_machine.py`
  - **Details:**
    - Single transition table in `tickets/state_machine.py` covering every state and guard from `ARCHITECTURE.md §6` (`Submitted`, `Rejected`, `Unrouted`, `Ingesting`, `Unreadable`, `Extracting`, `NeedsVerification`, `AutoChecking`, `Returned`, `GatePassed`, `SeniorReview`, `ReturnedBySenior`, `AwaitingFinalApproval`, `Approved`, `Released`, `Cancelled`, `Error`).
    - Raise `InvalidTransition` on disallowed moves; `SELECT ... FOR UPDATE` on ticket row inside transaction; write `audit_log` entry in the same transaction.
  - **Done When:** Unit tests cover 100% of allowed and forbidden transitions; coverage ≥90% on `state_machine.py`.
  - **Commit:** `feat(tickets): implement state machine and transactional audit logger`

- [x] **M1-T3: Auth (Google OIDC + Break-Glass Argon2id/TOTP) & Role Decorators**
  - **Owner:** Backend (ChatGPT)
  - **Depends On:** `M1-T1`
  - **Docs:** [TRD.md §1, §10](documents/TRD.md), [DRIVE_INTEGRATION.md §2, §6](documents/DRIVE_INTEGRATION.md), [CONVENTIONS.md §3](documents/CONVENTIONS.md)
  - **Files:** `src/gate/auth/oidc.py`, `src/gate/auth/local.py`, `src/gate/auth/decorators.py`, `src/gate/auth/routes.py`, `src/gate/api/auth.py`, `tests/integration/test_auth.py`
  - **Details:**
    - `Authlib` Google OIDC flow restricted to `GOOGLE_WORKSPACE_DOMAIN`; sync active status & `google_sub`.
    - Break-glass local admin login (`argon2-cffi` + `pyotp` mandatory TOTP), rate-limited via `Flask-Limiter`.
    - `@login_required`, `@requires_role(...)`, `@requires_rule_approver`, and `GET /api/v1/auth/me`.
  - **Done When:** Integration tests verify OIDC domain restriction, TOTP enforcement, CSRF rejection without token, and role 403s.
  - **Commit:** `feat(auth): add Google OIDC, break-glass TOTP login, and role guards`

- [x] **M1-T4: Core Ticket, Client & System Status API Endpoints + Thin Dashboard Routes**
  - **Owner:** Backend (ChatGPT)
  - **Depends On:** `M1-T2`, `M1-T3`
  - **Docs:** [TRD.md §9](documents/TRD.md), `TASK.md §3.2, §3.3`
  - **Files:** `src/gate/clients/services.py`, `src/gate/api/tickets.py`, `src/gate/api/clients.py`, `src/gate/api/system.py`, `src/gate/api/schemas.py`, `src/gate/dashboard/contracts.py`, `src/gate/dashboard/routes.py`, `tests/integration/test_api_core.py`
  - **Details:**
    - Implement `/api/v1/tickets`, `/api/v1/tickets/{id}`, `/api/v1/tickets/{id}/rounds/{n}`, `/cancel`, `/requeue`, `/clients`, `/clients/{id}/services`, `/system/status` using Pydantic v2 + Spectree (`/apidocs`).
    - Define a `DriveAccessChecker` protocol/dependency in `tickets/`/`api/` (defaulting to an active-user allow stub in `M1` dev/tests, replaced cleanly by `drive/access.py` in `M4-T2` without modifying `M1` endpoints).
    - Implement `dashboard/routes.py` rendering the exact templates and frozen context dicts defined in §3.3 (`login`, `totp`, `partials/system_banner`, `tickets/list`, `tickets/detail`, `clients/list`, `clients/detail`).
  - **Done When:** API integration tests pass for CRUD, role filters (`junior` sees own), state transitions, and Spectree `/apidocs` loads cleanly.
  - **Commit:** `feat(api): add core ticket, client, and dashboard route contracts`

- [x] **M1-T5: Frontend Auth, Ticket Queue/Detail & Client Master UI**
  - **Owner:** Frontend (Antigravity)
  - **Depends On:** `M0-T3`, `M1-T4`
  - **Docs:** [PRD.md US-4, US-7](documents/PRD.md), `TASK.md §3.2, §3.3`
  - **Files:** `src/gate/dashboard/templates/auth/login.html`, `auth/totp.html`, `tickets/list.html`, `tickets/detail.html`, `tickets/partials/ticket_table.html`, `tickets/partials/round_findings.html`, `clients/list.html`, `clients/detail.html`, `tests/ui/test_m1_pages.py`
  - **Details:**
    - Build clean, mobile-readable UI matching §3.3 context keys:
      - `login.html` & `totp.html`: Google Sign-In primary CTA + collapsible Break-Glass Admin form.
      - `tickets/list.html`: HTMX filter bar (`status`, `gate`, `client`, search) swapping `#ticket-table`.
      - `tickets/detail.html`: status pill, round tabs, findings grouped by severity, action buttons wired to `/api/v1/tickets/{id}/cancel` and `/requeue` (for `admin`).
      - `clients/list.html` & `clients/detail.html`: Senior+ client master & service catalogue forms posting with `X-CSRFToken`.
  - **Done When:** All M1 UI template tests pass, forms include CSRF tokens, role-gated buttons hide appropriately.
  - **Commit:** `feat(ui): implement auth, ticket queue/detail, and client master views`

---

### Milestone 2 — Pure Rule Engine & `#bill` Golden Tests (`M2`)
> **Goal ([README.md](documents/README.md)):** `#bill` rules run on structured Excel/Submission fixtures with exact expected findings and ≥90% coverage on `rules/`.

- [ ] **M2-T1: YAML Rule Loader, Parameter Loader & Strict Validation**
  - **Owner:** Backend (ChatGPT)
  - **Depends On:** `M0-T1`
  - **Docs:** [RULES.md §1–3, §7, §11](documents/RULES.md), [CONVENTIONS.md §1.4](documents/CONVENTIONS.md)
  - **Files:** `src/gate/rules/models.py`, `src/gate/rules/loader.py`, `rules/params/fy_2083_84.yaml`, `rules/approval_matrix.yaml`, `tests/unit/test_rule_loader.py`
  - **Details:**
    - `yaml.safe_load` + Pydantic v2 validation compiling immutable `RuleSet`.
    - Reject at load time: duplicate IDs, unknown check type, bad param shape, unknown `{placeholder}`, unknown field ref, missing `wiki_ref` on `blocker`/`major`, or unresolved `CONFIRM` in production mode (`RULES.md §11`).
    - Zero DB/network/file/clock imports inside `rules/engine.py` & `rules/checks/`.
  - **Done When:** Loader unit tests pass for valid and all invalid cases.
  - **Commit:** `feat(rules): add YAML rule loader, parameter schema, and load validation`

- [ ] **M2-T2: Check Registry & Pure Rule Engine Runner**
  - **Owner:** Backend (ChatGPT)
  - **Depends On:** `M2-T1`, `M1-T1` (`utils/dates_bs.py`, `utils/money.py`)
  - **Docs:** [RULES.md §4, §5, §8.1](documents/RULES.md), [TRD.md §7–8](documents/TRD.md)
  - **Files:** `src/gate/rules/checks/*.py`, `src/gate/rules/engine.py`, `src/gate/utils/words_np.py`, `tests/unit/test_checks.py`, `tests/unit/test_words_np.py`
  - **Details:**
    - Implement typed `BillSubmission`, `ClientContext`, `HistoryContext`, `FieldMeta`, `Finding`, `RunResult`.
    - Implement all non-history check functions in `RULES.md §4` (`required_field`, `regex`, `one_of`, `equals_ref`, `compare`, whitelisted `arithmetic` AST evaluator with `Decimal`, `sum_equals`, `each_row`, `date_bs_valid`, `date_in_window`, `sequence_next`, `no_duplicates`, `lookup_in_catalog`, `rate_within_agreed`, `words_match_amount` lakh/crore aware, `blocklist_terms`, `min_length`, `attachment_present`, `pdf_contains`, `confidence_at_least`, `custom`).
    - Implement confidence-aware evaluation (`RULES.md §4.1`, emitting `EXT-LOW` when Blocker/Major depends on unverified low-confidence field).
    - Sort findings by `(severity, rule_id)`.
  - **Done When:** Unit tests + `hypothesis` tests for `arithmetic` and `words_np` pass; `mypy --strict` and ≥90% coverage on `rules/`.
  - **Commit:** `feat(rules): implement pure rule engine and check registry`

- [ ] **M2-T3: `#bill` Rule Set (`BILL-001`..`BILL-026`), Official Excel Template & Golden Suite**
  - **Owner:** Backend (ChatGPT)
  - **Depends On:** `M2-T2`
  - **Docs:** [RULES.md §8, §12, §14](documents/RULES.md), [TRD.md §7](documents/TRD.md)
  - **Files:** `rules/bill/ruleset.yaml`, `src/gate/ingest/parsers/bill_excel.py`, `templates_xlsx/bill_v1.xlsx`, `tests/golden/bill/BILL-*/pass_01.xlsx`, `fail_01.xlsx`, `expected.yaml`, `tests/golden/test_bill_golden.py`
  - **Details:**
    - Write `PARSE-001..003` and `BILL-001..026` (non-history `#bill` rules) using `Decimal` and named ranges (`templates_xlsx/bill_v1.xlsx` with hidden template version cell).
    - Build at least 1 passing and 1 failing Excel fixture per rule + full-pack valid regression test (`0 Blockers, 0 Majors`).
  - **Done When:** All golden tests pass in CI (`pytest tests/golden/`); rule set passes loader validation.
  - **Commit:** `feat(rules): add bill ruleset, excel template parser, and golden fixtures`

- [ ] **M2-T4: Rules Management, Version Approval & Dry-Run API**
  - **Owner:** Backend (ChatGPT)
  - **Depends On:** `M2-T3`, `M1-T4`
  - **Docs:** [PRD.md US-6](documents/PRD.md), [TRD.md §9](documents/TRD.md), `TASK.md §3.2, §3.3`
  - **Files:** `src/gate/rules/service.py`, `src/gate/api/rules.py`, update `src/gate/dashboard/routes.py` (`/rules`, `/rules/<gate>/dry-run`), `tests/integration/test_rules_api.py`
  - **Details:** `GET /api/v1/rules/{gate}`, `POST /api/v1/rules/{gate}/versions/{v}/approve` (enforcing `can_approve_rules`), `POST /api/v1/rules/{gate}/dry-run` (uploads file, parses without creating ticket, returns findings), and `/rules` + `/rules/<gate>/dry-run` dashboard routes.
  - **Done When:** API tests pass for rule listing, dry-run preview, `can_approve_rules` enforcement (`403` for non-approver), and version activation.
  - **Commit:** `feat(rules): add rule management, approval, and dry-run api`

- [ ] **M2-T5: Frontend Rules Management & Dry-Run UI**
  - **Owner:** Frontend (Antigravity)
  - **Depends On:** `M2-T4`, `M0-T3`
  - **Docs:** [PRD.md US-6](documents/PRD.md), `TASK.md §3.3`
  - **Files:** `src/gate/dashboard/templates/rules/list.html`, `src/gate/dashboard/templates/rules/dry_run.html`, `tests/ui/test_rules_pages.py`
  - **Details:** Rule versions table (`draft`/`approved`/`retired`), Approve Draft CTA (visible only if `can_approve_rules`), Dry Run upload form + live findings preview table.
  - **Done When:** UI tests verify version list rendering, approver-only button gating, and dry-run form submission with CSRF.
  - **Commit:** `feat(ui): add rules management and dry-run views`

---

### Milestone 3 — OS-Isolated OCR Spike (Parallel with M1 & M2) (`M3`)
> **Goal ([README.md](documents/README.md), [CONVENTIONS.md §13](documents/CONVENTIONS.md), No-Docker Native Override):** OS-isolated `ocr-worker` process built; accuracy report on 200+ real documents; measured seconds/page; server sizing confirmed. *(No Frontend work in M3.)*

- [ ] **M3-T1: OS-Isolated `ocr-worker` Service & Preprocessing/Tesseract CLI (No Docker)**
  - **Owner:** Backend (ChatGPT)
  - **Depends On:** `M0-T2` *(runs parallel to M1/M2)*
  - **Docs:** [OCR_PIPELINE.md §4–6, §13, §15](documents/OCR_PIPELINE.md), [CONVENTIONS.md §1.12, §13](documents/CONVENTIONS.md), [TRD.md §10](documents/TRD.md)
  - **Files:** `deploy/systemd/gate-ocr-worker.service`, `src/gate/ocr/engine.py` (`OcrEngine` protocol), `src/gate/ocr/preprocess.py`, `src/gate/ocr/tesseract.py`, `src/gate/ocr/tables.py`, `src/gate/ocr/cli.py`, `tests/unit/test_ocr_preprocess.py`
  - **Details:**
    - **No Docker:** Isolate OCR natively using a dedicated Celery `ocr` queue + unprivileged OS user, strict subprocess timeouts (`OCR_PAGE_TIMEOUT_S`), pixel/file limits, and OS sandboxing in `gate-ocr-worker.service` on Linux prod (`PrivateNetwork=yes`, `ProtectSystem=strict`, `ReadOnlyPaths=/`, `ReadWritePaths=<working_copy_dir>`, `CPUQuota`, `MemoryMax`). Uses locally installed Tesseract 5 (`tessdata_best` `eng` + `nep`), `ocrmypdf`, `pypdfium2`, `opencv-python-headless`, `pillow-heif`, and LibreOffice headless.
    - Preprocessing: OSD rotation, contour perspective correction, deskew, 300 dpi normalization, shadow removal, adaptive threshold, border removal, multi-pass confidence fallback (`--psm 6/4/11`, `--oem 1`), Devanagari digit normalization (`०-९` → `0-9`).
  - **Done When:** CLI and Celery `ocr` worker run natively with local Tesseract/LibreOffice on test PDF/scan/photo/HEIC and emit TSV word boxes + confidences.
  - **Commit:** `feat(ocr): add OS-isolated ocr-worker service and preprocessing pipeline`

- [ ] **M3-T2: 200+ Document Accuracy Corpus, Anchor Prototype & Benchmark Runner**
  - **Owner:** Backend (ChatGPT) + Staff (document labelling)
  - **Depends On:** `M3-T1`
  - **Docs:** [OCR_PIPELINE.md §8, §14](documents/OCR_PIPELINE.md), [CONVENTIONS.md §13](documents/CONVENTIONS.md)
  - **Files:** `scripts/ocr_benchmark.py`, `tests/corpus/README.md`, `tests/corpus/runner.py`
  - **Details:**
    - Label 200+ anonymized/secure sample docs (native PDF, clean scan, phone photo, `eng`/`nep`).
    - Measure field-level accuracy vs targets (`invoice_no` ≥95%, `PAN` ≥98%, `date` ≥95%, `grand_total` ≥97%, `line_amounts` ≥95%), seconds/page/core, and % passing without verification vs needing verification vs unreadable.
    - Record server sizing decision (`4c/8GB` vs `8c/16GB`).
  - **Done When:** Benchmark report generated; CI corpus regression harness runnable.
  - **Commit:** `test(ocr): add accuracy corpus benchmark and regression runner`

---

### Milestone 4 — Mail & Google Drive Intake, Access Control & Safety (`M4`)
> **Goal ([README.md](documents/README.md)):** Files from mail and Drive reach the ingestion pipeline **only** when submitter passes Drive ACL; file revisions/hashes pinned; ClamAV & safety checks enforced.

- [ ] **M4-T1: File Safety Scanner (ClamAV, Magic Bytes, Bombs, Macro Rejection)**
  - **Owner:** Backend (ChatGPT)
  - **Depends On:** `M0-T2`, `M1-T1`
  - **Docs:** [OCR_PIPELINE.md §2, §12](documents/OCR_PIPELINE.md), [TRD.md §10](documents/TRD.md)
  - **Files:** `src/gate/safety/clamav.py`, `src/gate/safety/filetype.py`, `src/gate/safety/limits.py`, `tests/integration/test_safety.py`
  - **Details:**
    - Reject `.xlsm`/macros, executables, encrypted/password-protected PDFs/archives, decompression bombs (max 50 files / 100 MB expanded / 1 zip nesting level, 100 MP image cap, configurable file size limit).
    - Quarantine/reject infected files via `clamd` before any parser touches them; store working copies in encrypted volume with SHA-256 + TTL cleanup task.
  - **Done When:** Safety tests prove EICAR virus, macro `.xlsm`, zip bomb, and password PDF are rejected cleanly without crashing worker.
  - **Commit:** `feat(safety): add clamav scanning, magic-byte validation, and bomb guards`

- [ ] **M4-T2: Google Drive Client, DWD Impersonation, Access Check (`AC-1`..`AC-12`) & Poller**
  - **Owner:** Backend (ChatGPT)
  - **Depends On:** `M4-T1`, `M1-T1`
  - **Docs:** [DRIVE_INTEGRATION.md §1–10, §12](documents/DRIVE_INTEGRATION.md), [CONVENTIONS.md §1.11, §14](documents/CONVENTIONS.md)
  - **Files:** `src/gate/drive/client.py`, `src/gate/drive/access.py`, `src/gate/drive/pin.py`, `src/gate/drive/poller.py`, `src/gate/tasks/drive_tasks.py`, `tests/integration/test_drive_access.py`
  - **Details:**
    - Spike first: test Shared Drive + Service Account (DWD impersonation for reads, SA Contributor for writes).
    - `access.py`: check submitter/reviewer/approver Drive read access on client folder & files (cached ≤5 min), log every read/write/impersonation/denial to `drive_access_log` & `audit_log` (`AC-10`). Deny by default (`AC-1`), never create share links (`AC-7`).
    - `poller.py`: poll `changes.list` every `DRIVE_POLL_SECONDS` using persisted `drive_sync_state.page_token`; 20-sec settling guard; ignore `appProperties.gate_source == "gate"`; stamp `gate_ticket`; pin `fileId`, `headRevisionId`, `md5Checksum`, `modifiedTime`, SHA-256; support Drive resubmissions (`QG-XXXX` prefix or same subfolder).
    - Update `/api/v1/system/status` Drive health signal.
  - **Done When:** Integration tests (against test Shared Drive) prove access denial at intake/fetch/view/write, `changes.list` resume after 1h stop, and large-upload settling.
  - **Commit:** `feat(drive): add Drive client, ACL enforcement, file pinning, and poller`

- [ ] **M4-T3: IMAP/SMTP Mail Poller, Parser, Loop Guard & Intake Router**
  - **Owner:** Backend (ChatGPT)
  - **Depends On:** `M4-T1`, `M4-T2`, `M1-T2`
  - **Docs:** [PRD.md US-1, US-3](documents/PRD.md), [ARCHITECTURE.md §7](documents/ARCHITECTURE.md), [TRD.md §5](documents/TRD.md), [CONVENTIONS.md §6](documents/CONVENTIONS.md)
  - **Files:** `src/gate/mailio/imap_client.py`, `src/gate/mailio/smtp_client.py`, `src/gate/mailio/parsing.py`, `src/gate/mailio/threading.py`, `src/gate/ingest/intake.py`, `src/gate/tasks/mail_tasks.py`, `tests/integration/test_mail_intake.py`
  - **Details:**
    - `poll_mailbox` Celery task guarded by Redis lock; idempotent insert into `mail_messages` by `(mailbox, imap_uidvalidity, imap_uid)` + `message_id`.
    - Sender allow-list + DKIM/SPF `Authentication-Results` check + `Auto-Submitted` / `Precedence: bulk` / self-address loop protection + hourly reply cap.
    - Parse `#gate` tag (case-insensitive; reject unknown or multiple tags with instructions), `client:<CODE>`, and resubmission link (subject ticket ID → `In-Reply-To`/`References` → reject with instructions). Refuse resubmission on `Approved` tickets.
    - Run Drive access check (`AC-1`) for email submitter before accepting into `Ingesting`. Move mail to `Processed`/`Rejected`/`Error` only after DB commit.
  - **Done When:** Fake IMAP/SMTP integration tests prove idempotent processing, threading, loop prevention, and ACL denial.
  - **Commit:** `feat(mail): add idempotent IMAP poller, mail parser, and intake router`

---

### Milestone 5 — Extraction, Classification, Confidence & Verification Screen (`M5`)
> **Goal ([README.md](documents/README.md)):** Any supported file becomes a typed `Submission` with evidence & confidence; low-confidence/unrouted files route through Verification / Unrouted UI cleanly.

- [ ] **M5-T1: Document Normalization, Classification & Unrouted Queue**
  - **Owner:** Backend (ChatGPT)
  - **Depends On:** `M3-T1`, `M4-T2`, `M4-T3`
  - **Docs:** [OCR_PIPELINE.md §2, §3, §7](documents/OCR_PIPELINE.md), [PRD.md US-11](documents/PRD.md)
  - **Files:** `src/gate/ingest/normalize.py`, `src/gate/ingest/classify.py`, `src/gate/api/tickets.py` (`/route`), `src/gate/tasks/ingest_tasks.py`, `tests/unit/test_classifier.py`
  - **Details:**
    - Route native Excel/CSV, native PDF (`pdfplumber`), scanned/mixed PDF (`ocr-worker`), images/HEIC, `.docx`, legacy `.doc/.xls/.odt/.ods` (sandbox LibreOffice), Google Docs/Sheets/Slides export, bounded `.zip`.
    - Cache OCR results in `ocr_pages` by document SHA-256 (`US-10 AC5`).
    - Keyword-scoring classifier (`#bill`, `#vat`, `#tds`, `#bank`, `#ledger`) using versioned params; if top score `< min` or `< 1.5x` second score, set status `Unrouted` + store top candidates.
    - Beat task: remind submitter & senior if `Unrouted` > 4 hours (`US-11 AC3`).
  - **Done When:** Classifier & normalizer tests pass for every supported file type + Unrouted routing flow.
  - **Commit:** `feat(ingest): add multi-format normalization, OCR caching, and classifier`

- [ ] **M5-T2: Field Extraction (Profiles, Anchors, Patterns), Confidence & Self-Checks**
  - **Owner:** Backend (ChatGPT)
  - **Depends On:** `M5-T1`, `M2-T2`
  - **Docs:** [OCR_PIPELINE.md §8–9](documents/OCR_PIPELINE.md), [RULES.md §4.1–4.2](documents/RULES.md)
  - **Files:** `src/gate/extract/profiles.py`, `src/gate/extract/anchors.py`, `src/gate/extract/patterns.py`, `src/gate/extract/confidence.py`, `src/gate/extract/parsers/bill.py`, `src/gate/api/profiles.py`, `tests/unit/test_extract_bill.py`
  - **Details:**
    - Implement 3-tier extraction: (1) `layout_profiles` zones, (2) anchor + proximity rules (`Invoice No`, `Date`, `मिति`, `PAN`, `Total`), (3) pattern search (`^\d{9}$`, BS date, lakh commas). Store `value_raw`, `value_ocr`, `page_no`, `bbox`, `method`, `ocr_conf`, `confidence`, `status`.
    - Self-checks: format + arithmetic cross-check boosting/lowering confidence; numeric confusion correction (`O/0`, `l/1`, `S/5`, `B/8`) **only** inside numeric fields passing field validator.
    - Emit `EXT-001..005` findings; if any required field `< 0.70` or missing (or `0.70..0.90` on Blocker/Major rule), transition to `NeedsVerification` and notify submitter with link.
    - Alternate OCR candidate retry on arithmetic failure (`RULES.md §4.1`).
  - **Done When:** Extraction tests prove `FieldMeta` accuracy, `NeedsVerification` gating, and `EXT-001..005` outputs.
  - **Commit:** `feat(extract): add profile/anchor/pattern extractor and confidence scoring`

- [ ] **M5-T3: Verification & Layout Profile API Endpoints**
  - **Owner:** Backend (ChatGPT)
  - **Depends On:** `M5-T2`, `M1-T4`
  - **Docs:** [OCR_PIPELINE.md §10](documents/OCR_PIPELINE.md), [TRD.md §9](documents/TRD.md), `TASK.md §3.2, §3.3`
  - **Files:** `src/gate/api/verification.py`, `src/gate/dashboard/routes.py` (`/tickets/unrouted`, `/tickets/<ticket_no>/verify`), `tests/integration/test_verification_api.py`
  - **Details:**
    - `GET /api/v1/tickets/{id}/verification` + `GET /api/v1/tickets/{id}/documents/{doc_id}/pages/{page_no}/image` (serves rasterized PNG from encrypted volume after Drive ACL check).
    - `PUT /api/v1/tickets/{id}/verification`: audit-log every edit (`value_ocr` vs `value_final`, actor, timestamp), mark `verified`/`corrected`, transition `NeedsVerification → AutoChecking`, enqueue rule run.
    - `ocr_edits_summary` in `GET /api/v1/tickets/{id}` showing which edits flipped a rule from fail → pass (`OCR_PIPELINE.md §10`).
  - **Done When:** API tests verify edit audit log, ACL enforcement on page images, and re-triggering of `AutoChecking`.
  - **Commit:** `feat(api): add verification endpoints, page image serving, and edit audit`

- [ ] **M5-T4: Frontend Verification Screen (Canvas/SVG Overlay) & Unrouted Queue UI**
  - **Owner:** Frontend (Antigravity)
  - **Depends On:** `M5-T3`, `M1-T5`
  - **Docs:** [PRD.md US-10, US-11](documents/PRD.md), [OCR_PIPELINE.md §10](documents/OCR_PIPELINE.md), `TASK.md §3.3`
  - **Files:** `src/gate/dashboard/templates/tickets/verify.html`, `src/gate/dashboard/templates/tickets/unrouted.html`, `src/gate/dashboard/templates/profiles/list.html`, `src/gate/dashboard/static/js/verify_overlay.js`, update `tickets/detail.html` (add Senior "Edits since OCR" panel), `tests/ui/test_verify_ui.py`
  - **Details:**
    - `verify.html` + `verify_overlay.js`: split view — page image + responsive SVG overlay drawing normalized `[x1,y1,x2,y2]` boxes; clicking an input highlights its box on the right page; keyboard navigation (`Tab`/`Enter`); status color badges (`accepted`/`check`/`verify`); submits via `PUT /api/v1/tickets/{id}/verification`; optional "Save as layout profile" modal (`POST /api/v1/profiles`) for `senior+`.
    - `unrouted.html`: candidate gate badges + 1-click route form (`POST /api/v1/tickets/{id}/route`).
    - `detail.html`: Senior "Edits since OCR" panel highlighting edits that changed a rule outcome.
  - **Done When:** UI tests verify SVG overlay coordinate rendering, form submission payload format, and Senior edit-audit display.
  - **Commit:** `feat(ui): build OCR verification overlay screen and unrouted queue`

---

### Milestone 6 — History Store, Legacy Backfill & History Rules (`M6`)
> **Goal ([README.md](documents/README.md)):** Past approved data & confirmed legacy backfill drive `HIST-01`..`HIST-13` checks with waivers and evidence links.

- [ ] **M6-T1: Immutable History Store, Materialized Summaries & `HistoryContext` Loader**
  - **Owner:** Backend (ChatGPT)
  - **Depends On:** `M1-T2`, `M2-T2`
  - **Docs:** [HISTORY_REFERENCE.md §2–3, §9–10](documents/HISTORY_REFERENCE.md), [CONVENTIONS.md §1.14](documents/CONVENTIONS.md)
  - **Files:** `src/gate/history/store.py`, `src/gate/history/context.py`, `src/gate/history/stats.py`, `tests/unit/test_history_stats.py`, `tests/integration/test_history_store.py`
  - **Details:**
    - Write `history_facts` and `counterparties` **only inside the `Approved` transition transaction** (`store.py`). Immutable facts (corrections use `superseded_by`).
    - Single-batch `HistoryContext` loader scoped to one `client_id` (`< 300 ms` target; `AC-11`).
    - Robust statistics in `stats.py` (`median`, `MAD`, `0.6745 * (x - median) / MAD`, `rapidfuzz` token-set ratio).
  - **Done When:** Integration tests confirm non-approved tickets never enter history and `HistoryContext` loads in `< 300 ms`.
  - **Commit:** `feat(history): add immutable history store and batch context loader`

- [ ] **M6-T2: History Checks (`HIST-01`..`HIST-13`), `#bill` History Rules & Calibration**
  - **Owner:** Backend (ChatGPT)
  - **Depends On:** `M6-T1`, `M2-T3`
  - **Docs:** [HISTORY_REFERENCE.md §4–7, §11](documents/HISTORY_REFERENCE.md), [RULES.md §8.2 (`BILL-027`..`BILL-035`), §8.5](documents/RULES.md)
  - **Files:** `src/gate/rules/checks/history.py`, `rules/bill/ruleset.yaml` (add `BILL-027`..`BILL-035`), `tests/golden/bill/BILL-027..035/`, `tests/unit/test_history_checks.py`
  - **Details:**
    - Implement `history_next_number`, `history_duplicate`, `history_rate_drift`, `history_outlier`, `history_period_variance`, `history_missing_recurring`, `history_counterparty`, `history_carry_forward`, `history_repeat_error`, plus round regression (`HIST-12`) & prior exception (`HIST-13`).
    - Enforce `min_samples` (`insufficient history` Info note), learning mode (Info only first 3 months / <5 samples), and rich evidence references with Drive file IDs (filtered by viewer Drive ACL at render time).
  - **Done When:** Synthetic series fixtures + `hypothesis` order-invariance tests + golden tests for `BILL-027`..`035` pass.
  - **Commit:** `feat(rules): implement history checks HIST-01..13 and bill history rules`

- [ ] **M6-T3: Waivers, Legacy Drive Backfill Job & History API**
  - **Owner:** Backend (ChatGPT)
  - **Depends On:** `M6-T2`, `M4-T2`
  - **Docs:** [HISTORY_REFERENCE.md §6, §8](documents/HISTORY_REFERENCE.md), [PRD.md US-12](documents/PRD.md), `TASK.md §3.2, §3.3`
  - **Files:** `src/gate/history/backfill.py`, `src/gate/tasks/backfill_tasks.py`, `src/gate/api/history.py` (`/findings/{id}/waive`, `/history/{client}/{key}`, `/waivers`, `/history/backfill`), `src/gate/dashboard/routes.py` (`/history/waivers`, `/history/backfill`), `tests/integration/test_history_api.py`
  - **Details:** Waivers block arithmetic/identity/exact-duplicate Blockers (`HISTORY_REFERENCE.md §6`); backfill runs at low priority, pauses when live `ocr` queue is non-empty (`OPERATIONS.md §6`), idempotent by `(drive_file_id, revision)`, tags `legacy-unverified` until senior samples & confirms ≥20 records.
  - **Done When:** End-to-end test confirms waiver suppresses repeat finding with note, arithmetic blocker cannot be waived, and backfill promotes verified batches.
  - **Commit:** `feat(history): add waivers, legacy backfill job, and history api`

- [ ] **M6-T4: Frontend History Waivers & Legacy Backfill UI**
  - **Owner:** Frontend (Antigravity)
  - **Depends On:** `M6-T3`, `M1-T5`
  - **Docs:** [HISTORY_REFERENCE.md §6, §8](documents/HISTORY_REFERENCE.md), [PRD.md US-12](documents/PRD.md), `TASK.md §3.3`
  - **Files:** `src/gate/dashboard/templates/history/waivers.html`, `src/gate/dashboard/templates/history/backfill.html`, update `tickets/detail.html` (Waive modal on eligible findings + Useful/False-alarm feedback buttons), `tests/ui/test_history_pages.py`
  - **Details:** Waive modal (mandatory reason + optional expiry) on non-Blocker history findings in `detail.html`; Waivers review table; Backfill trigger & 20-record sample confirmation checklist.
  - **Done When:** UI tests verify waiver modal suppression rules, waivers table, and backfill checklist rendering.
  - **Commit:** `feat(ui): add history waivers and legacy backfill views`

---

### Milestone 7 — Approvals, Threaded Replies & Drive Outputs (`O1`–`O6`) (`M7`)
> **Goal ([README.md](documents/README.md)):** Full submission → findings → resubmit → senior review → multi-step approval → release lifecycle works end-to-end via Email, Drive, and Dashboard.

- [ ] **M7-T1: Approval Matrix Engine & Approval/Return/Release API**
  - **Owner:** Backend (ChatGPT)
  - **Depends On:** `M1-T2`, `M2-T1`, `M6-T1`
  - **Docs:** [PRD.md US-4, US-5](documents/PRD.md), [RULES.md §9](documents/RULES.md), [TRD.md §9](documents/TRD.md)
  - **Files:** `src/gate/approvals/matrix.py`, `src/gate/approvals/services.py`, `src/gate/api/approvals.py` (`/approve`, `/return`, `/release`), `tests/integration/test_approvals.py`
  - **Details:**
    - Compute required steps from `rules/approval_matrix.yaml` (escalating by `grand_total` / `risk_level`).
    - Enforce `submitter_cannot_approve`, `same_person_cannot_approve_twice`, and reviewer/approver Drive ACL (`AC-6`).
    - On final approval: transition to `Approved` and write approved data to `history_facts` in the same transaction; enqueue `O6` certificate generation.
  - **Done When:** Integration tests verify escalation matrix, self-approval denial, Drive ACL denial for approver, and atomic history commit.
  - **Commit:** `feat(approvals): add approval matrix engine and workflow endpoints`

- [ ] **M7-T2: Output Generators (`O2`–`O6`) & Drive `GateOutput` / `Approved` Writer**
  - **Owner:** Backend (ChatGPT)
  - **Depends On:** `M7-T1`, `M4-T2`, `M5-T1`
  - **Docs:** [OCR_PIPELINE.md §11](documents/OCR_PIPELINE.md), [DRIVE_INTEGRATION.md §10](documents/DRIVE_INTEGRATION.md)
  - **Files:** `src/gate/outputs/findings_report.py` (`O2` PDF via `reportlab`), `src/gate/outputs/data_workbook.py` (`O3` XLSX via `openpyxl`), `src/gate/outputs/annotate.py` (`O4` PDF/PNG via `pypdf`/Pillow), `src/gate/outputs/certificate.py` (`O6` PDF), `src/gate/drive/writer.py`, `tests/integration/test_outputs.py`
  - **Details:**
    - Naming: `<ticket>_R<round>_<type>.<ext>` under `<ClientCode>/GateOutput/<ticket>/round-<n>/`, stamped `appProperties.gate_source = "gate"`.
    - `O5` searchable PDF/A from `ocrmypdf` saved when source was scanned.
    - Never overwrite/delete Drive files; never create share links (`AC-7`). Copy `O6` certificate to `Approved/` on final approval if configured.
  - **Done When:** All `O2`–`O6` generators produce valid non-empty files with round hashes/approvals; Drive writer tests pass.
  - **Commit:** `feat(outputs): add O2-O6 report, workbook, annotation, and certificate generators`

- [ ] **M7-T3: Threaded Email Replies (`O1`), Notifications & Round Diffs**
  - **Owner:** Backend (ChatGPT)
  - **Depends On:** `M7-T2`, `M4-T3`
  - **Docs:** [PRD.md US-2, US-4](documents/PRD.md), [RULES.md §8.4](documents/RULES.md), [TRD.md §5](documents/TRD.md), [CONVENTIONS.md §6](documents/CONVENTIONS.md)
  - **Files:** `src/gate/notify/composer.py`, `src/gate/notify/templates/*.txt`, `*.html`, `src/gate/tasks/notify_tasks.py`, `tests/integration/test_notifications.py`
  - **Details:**
    - Compute round diff vs prior round (`new`, `still_open`, `resolved`).
    - Plain-text first + mobile-friendly HTML; truncate findings at 25 with dashboard link; include `O1`–`O4` Drive links (no raw file attachment back to junior); set `In-Reply-To`, `References`, `Auto-Submitted: auto-replied`, `X-Gate-Ticket`, `X-Gate-Round`.
    - Notify senior on `GatePassed`; notify junior on `ReturnedBySenior` and `Approved`.
  - **Done When:** Integration tests verify email headers, round diff calculation, 25-finding truncation, and full email→resubmit→approve flow.
  - **Commit:** `feat(notify): add threaded email replies and workflow notifications`

- [ ] **M7-T4: Frontend Review, Approval & Output Polish on Ticket Detail**
  - **Owner:** Frontend (Antigravity)
  - **Depends On:** `M7-T1`, `M7-T2`, `M1-T5`
  - **Docs:** [PRD.md US-4, US-5, US-15](documents/PRD.md), `TASK.md §3.3`
  - **Files:** Update `src/gate/dashboard/templates/tickets/detail.html`, `src/gate/dashboard/templates/tickets/partials/approval_panel.html`, `tests/ui/test_m7_review_ui.py`
  - **Details:**
    - Render approval chain timeline (steps, required role, approver, timestamp, comment).
    - Approve / Return (with mandatory comment box) / Mark Released controls dynamically gated by permissions (`can_approve`, `can_release`).
    - Display `O2`–`O6` Drive output links and `source_changed` warning banner on pinned documents.
  - **Done When:** UI tests verify role-gated approval controls, mandatory return comment validation, and output links display.
  - **Commit:** `feat(ui): complete approval workflow panel and Drive outputs display`

---

### Milestone 8 — Reports, Monitoring, 24/7 Hardening & Failure Drills (`M8`)
> **Goal ([README.md](documents/README.md), [OPERATIONS.md](documents/OPERATIONS.md)):** Manager reports, alerts, heartbeat, backups, runbooks, and failure drills all pass.

- [ ] **M8-T1: Reporting Queries, CSV Export & Reports API**
  - **Owner:** Backend (ChatGPT)
  - **Depends On:** `M7-T1`
  - **Docs:** [PRD.md US-8](documents/PRD.md), [TRD.md §9](documents/TRD.md), `TASK.md §3.2, §3.3`
  - **Files:** `src/gate/reports/queries.py`, `src/gate/reports/csv_export.py`, `src/gate/api/reports.py`, `src/gate/dashboard/routes.py` (`/reports`), `tests/integration/test_reports_api.py`
  - **Details:** First-pass rate, avg rounds, most failed rules, time-in-state turnaround (`junior`, `gate`, `senior`, `approval`), filterable by date/gate/client/junior, CSV export (`manager+` only).
  - **Done When:** Report queries verified against test data; CSV export downloads valid UTF-8 CSV; `junior`/`senior` blocked (`403`).
  - **Commit:** `feat(reports): add quality/turnaround reporting queries and csv export`

- [ ] **M8-T2: Frontend Manager Reports UI**
  - **Owner:** Frontend (Antigravity)
  - **Depends On:** `M8-T1`, `M0-T3`
  - **Docs:** [PRD.md US-8](documents/PRD.md), `TASK.md §3.3`
  - **Files:** `src/gate/dashboard/templates/reports/index.html`, `tests/ui/test_reports_ui.py`
  - **Details:** Filterable KPI cards (first-pass rate, avg rounds), most-failed rules table, time-in-state breakdown, and Export CSV link (`/api/v1/reports/export.csv`).
  - **Done When:** UI tests verify KPI rendering, filter submission, and `manager+` visibility.
  - **Commit:** `feat(ui): add manager quality and turnaround reports view`

- [ ] **M8-T3: Heartbeat, SLA Escalations, Alerts, Backups & Runbooks (No Docker)**
  - **Owner:** Backend (ChatGPT) + Ops
  - **Depends On:** `M7-T3`, `M4-T2`, `M4-T3`
  - **Docs:** [OPERATIONS.md §3–12](documents/OPERATIONS.md), [TRD.md §12, §14–15](documents/TRD.md)
  - **Files:** `src/gate/tasks/ops_tasks.py` (heartbeat ping every 5m, SLA reminders/escalations, daily admin digest, stale poll/queue/ClamAV/SA-key alerts), `deploy/systemd/gate-backup.service`, `deploy/systemd/gate-backup.timer`, `scripts/backup.sh`, `scripts/restore_drill.sh`, `docs/runbooks/01..10.md`
  - **Details:**
    - Native `pg_dump` + `restic` scheduled via `systemd` timer / cron (no Docker backup container).
    - Wire degraded banner feeds into `GET /api/v1/system/status` (mail/Drive poll stale >10m, OCR queue failure/backlog).
    - Write all 10 runbooks listed in `OPERATIONS.md §12` (adapted for native `systemd` / OS services instead of Docker).
  - **Done When:** Failure drills pass (kill worker, cut network, expire token, fill disk simulation, backup + clean-machine restore smoke test timed ≤4h).
  - **Commit:** `feat(ops): add heartbeat, monitoring alerts, native restic backups, and runbooks`

---

### Milestone 9 — `#bill` Pilot & Calibration (`M9`)
> **Goal ([README.md](documents/README.md)):** 1-month pilot with 2 juniors & 3 clients; confirm all `CONFIRM` params; calibrate history false-alarm rate ≤20%; measure PRD §9 metrics.

- [ ] **M9-T1: Pre-Pilot Parameter Audit & Production Readiness Checklist**
  - **Owner:** Backend (ChatGPT) + Seniors / Partners
  - **Depends On:** `M8-T3`
  - **Docs:** [PRD.md §9, §14](documents/PRD.md), [RULES.md §7](documents/RULES.md), [DRIVE_INTEGRATION.md §14](documents/DRIVE_INTEGRATION.md)
  - **Details:**
    - Resolve all `CONFIRM` items in `rules/params/fy_2083_84.yaml` (loader blocks prod startup if any `CONFIRM` remains in used params).
    - Complete `DRIVE_INTEGRATION.md §14` admin checklist + run Drive access denial script.
    - Review weekly history Useful / False-alarm feedback (`HISTORY_REFERENCE.md §7`) and promote rules only when false-alarm rate ≤20% over ≥30 findings.
  - **Done When:** Pilot runs 1 month with zero lost/duplicate mails, zero post-approval billing errors, P95 reply ≤5 min (≤10 pages), and metrics reviewed.
  - **Commit:** `chore(release): finalize fy_2083_84 params and pilot readiness`

---

### Milestone 10 — Additional Gates Expansion (`M10`)
> **Goal ([README.md](documents/README.md), [ARCHITECTURE.md §12](documents/ARCHITECTURE.md), [RULES.md §13](documents/RULES.md)):** Add `#vat`, `#tds`, `#ledger`, `#bank`, `#payroll`, `#itr`, `#mail` one gate at a time without modifying core engine code.

- [ ] **M10-T1..T7: Per-Gate Expansion Template (Repeat Once Per Gate)**
  - **Gates in order:** `#vat`, `#tds`, `#ledger`, `#bank`, `#payroll`, `#itr`, `#mail`
  - **Owner:** Backend (ChatGPT) + Seniors (rules) | Frontend (Antigravity only if gate needs specific `O7` worksheet link/column)
  - **Files per gate:** `rules/<gate>/ruleset.yaml`, `templates_xlsx/<gate>_v1.xlsx`, `src/gate/ingest/parsers/<gate>.py`, `src/gate/extract/parsers/<gate>.py`, optional `O7` generator in `src/gate/outputs/`, `tests/golden/<gate>/*`
  - **Done When:** Golden tests (pass + fail per rule + full regression) pass, senior peer review approved, Rule Approver activates version.
  - **Commit:** `feat(gate-<name>): add <gate> ruleset, parser, outputs, and golden tests`

---

## 6. Copy-Paste Handoff Prompts (Use Per Task)

### Prompt Header for ChatGPT (Backend Tasks)
> We are working on **Task `<TASK_ID>`** from `TASK.md`.
> Strictly follow `documents/CONVENTIONS.md`, `documents/GITHUB.md`, and the exact **File Ownership Matrix** (`TASK.md §2`) and **Frozen Contracts** (`TASK.md §3`).
> **No Docker:** Do **NOT** create or reference `Dockerfile*`, `docker-compose.yml`, or container commands—run everything natively via `uv` + OS services (`TASK.md §1.5`).
> Do **NOT** create or modify Frontend templates/static files (`src/gate/dashboard/templates/**`, `src/gate/dashboard/static/**`).
> Implement only the files listed under `<TASK_ID>`, write unit/integration tests, and verify with `ruff`, `mypy --strict`, and `pytest`.

### Prompt Header for Antigravity (Frontend Tasks)
> We are working on **Task `<TASK_ID>`** from `TASK.md`.
> Use GRAVITAS (`C:\Users\DevSamyog\.gemini\config\skills\gravitas\SKILL.md`) strictly on every step.
> Strictly follow `TASK.md §2` (**Frontend Ownership**: only edit `src/gate/dashboard/templates/**`, `src/gate/dashboard/static/**`, and `tests/ui/**`) and `TASK.md §3` (**Frozen API & Jinja Context Contracts**).
> Do **NOT** modify Backend domain, model, API, or worker Python files, and do **NOT** introduce Node/Docker tooling. Use Jinja2 + HTMX + Pico CSS + `csrf.js`, and verify all UI tests pass.
