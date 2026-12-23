# Auditro

Auditro is a Windows desktop workspace for accounting teams. It brings daily work assignment, deterministic document checks, ticket review, and an auditable activity history into one PySide6 application.

The application is built with Python 3.12 and PySide6. Supabase provides shared data, authentication, row-level security, and realtime updates. Local file checks use Python rules and document-processing tools. Optional n8n workflows and a headless Python worker support Drive and company-email intake.

## Project status

The repository contains working application code, tests, migrations, and exported workflow definitions. Some end-to-end workflows and all owner-project validation are still outstanding. See [TASK.md](documents/TASK.md) for the task-by-task status and acceptance criteria.

| Area | Current status |
|---|---|
| Desktop shell, task workspace, rule engine, tickets, client catalogue, and core review screens | Implemented milestones are recorded in `TASK.md`; see the M13 backlog for incomplete end-to-end connections. |
| Live Supabase workspace and clean Windows pilot | Pending owner Supabase settings, live role/RLS checks, and a clean-machine pilot. |
| Local bill intake | Check File accepts XLSX, PDF, DOCX, and supported images; scan OCR, field review/recheck, searchable O5 text, persisted Unrouted routing, and a scanner watch folder are implemented locally. PDF/A conformance remains open. |
| Drive Link Gate | Desktop and worker paths use the shared multi-format bill check and same-client released-history rules. Revisions are pinned and checked in Ticket Review; O2–O6 can upload to a client-scoped GateOutput folder; Drive access events use a protected audit RPC. Migrations `0019`–`0028` cover source/OCR evidence, task linkage, released history, Unrouted routing, and Drive audit. Live Supabase, Drive, Gmail, and n8n checks remain pending. |
| Staff & client access | The Admin-only Staff & Access screen, audited profile/membership RPCs, and company-domain invitation Edge Function are implemented locally. Migration `0025`, function deployment, invitation mail, and live RLS behavior remain unverified. |
| Daily Task comments | Local UI, service, migration, and tests are implemented in M14-T11. Live Supabase validation remains pending. |
| Other M14 workspace features | Batch checking uses the same released-history context as single-file checks. Scanner watch, the manually configured compliance calendar, pending document requests/reminder drafts, Ctrl+K global search, task timers, leave handover, and refresh-detected tray notifications have local flows; Realtime notifications and owner-project validation remain open. |
| Reports | Manager reports can filter task/ticket data by AD date, client, and staff; show task status, overdue/unstarted counts, gate quality, timer minutes vs estimates, and current ticket-state age; and export the loaded summary. Historical time in prior ticket states remains open. |

Passing local tests does not establish live Supabase, Google Drive, Gmail, n8n, or installer behavior. Record actual validation results in `TASK.md` before marking those tasks complete.

## Main capabilities

- **Master Tasks and Daily Tasks:** maintain recurring work templates, generate dated tasks, assign work, and let staff pick open tasks with atomic ownership.
- **Gate task progress:** open Check File from an assigned in-progress gate task; its ticket and returned rounds stay linked to the task, which completes after ticket release. General tasks require a completion note.
- **Quality Review Gate:** run deterministic rules against supported bill inputs, view findings, and persist ticket submissions when connected to Supabase.
- **History-aware bill review:** compare a bill with same-client invoices and item rates from released tickets; matching history and active waivers are loaded through an authenticated client-scoped RPC.
- **Review workflow:** browse tickets and rounds, verify fields where connected, and use role-controlled approval actions.
- **Activity history:** review and export scoped staff activity.
- **Client catalogue:** maintain client and service records through the service layer.
- **Staff & client access:** Admin can invite company-domain staff, manage roles and rule approval access, and grant or revoke client file access. Deactivation requires task handover; privileged Auth credentials stay in the server function.
- **Task comments:** post append-only comments on Daily Tasks as the assignee or an Admin/Manager.
- **Compliance calendar:** view client VAT/TDS/payroll due dates entered from firm-approved sources, with BS dates and audited manager completion reasons.
- **Pending client documents:** track requested files and copy a clear reminder draft without sending it automatically.
- **Global search:** open Ctrl+K to find authorized clients, tickets, invoice numbers, or PAN values.
- **Reports:** filter review metrics by AD dates, client, and staff; compare task timers with estimates; export the displayed report scope.
- **Batch and scan intake:** check folders of up to 50 bills, detect duplicates in that batch, and watch a selected scanner folder for new files.
- **Desktop work controls:** use refresh-detected tray alerts, task timers, and an Admin leave handover for open assignments.
- **Optional integrations:** use per-user Drive OAuth, optional PII-redacted advisory AI, and n8n workflow definitions with a separately supervised Python worker.

Gate pass/fail decisions come from deterministic rules. Optional AI provides advice only and cannot decide or change a verdict.

## Architecture

```mermaid
flowchart LR
    Staff["Staff Windows PC\nPySide6 app"] --> Services["Python services\nTasks, tickets, rules"]
    Services --> Supabase[("Supabase\nPostgreSQL, Auth, RLS")]
    Services --> Local["Local document checks\nOCR and rule engine"]
    Automation["Optional automation PC\nn8n + Python worker"] --> Supabase
    Automation <--> Drive["Google Drive and Gmail"]
```

The desktop app uses the Supabase public anon key and the signed-in user's session. Service-role credentials and Google service credentials belong only on the protected automation PC. Shared task and ticket data lives in Supabase; the desktop app does not use SQLite or an offline task database.

## Requirements

- Windows 10 or 11 for the desktop application and installer.
- Python 3.12.
- [`uv`](https://docs.astral.sh/uv/) for dependency management and commands.
- A Supabase project for sign-in and shared workspace features.
- Tesseract 5 with `eng` and `nep` data for OCR workflows.
- Node.js and n8n only if the optional automation workflows are being configured.

## Run locally

From the repository root in PowerShell:

```powershell
uv sync --group dev
Copy-Item .env.example .env
```

Edit `.env` and set the Supabase project URL and **public anon key** for a development project:

```dotenv
SUPABASE_URL=https://your-project.supabase.co
SUPABASE_ANON_KEY=your-public-anon-key
```

Start the desktop application:

```powershell
uv run auditro
```

Without Supabase settings, the app opens its local development shell. Authentication, shared task data, tickets, and other cloud-backed features need a configured Supabase project. Local file checks can run in the desktop app without storing shared task data locally.

To enable desktop Google Drive linking, set the public OAuth client ID and a loopback redirect URI registered in the Google OAuth client. Do not add a client secret to the app:

```dotenv
GOOGLE_OAUTH_CLIENT_ID=your-public-oauth-client-id.apps.googleusercontent.com
GOOGLE_OAUTH_REDIRECT_URI=http://127.0.0.1:53682/callback
```

The app stores each signed-in user's Drive tokens in Windows Credential Manager. Check File validates the selected client's configured Drive folder and can submit source and OCR evidence when Supabase is configured. Reviewers can compare the saved revision with the current Drive file, and exported outputs can be uploaded into the selected client's private `GateOutput` folder. Uploads create new files and track partial progress so a retry skips files already uploaded.

### Supabase setup

Use a dedicated development or test project. Apply the SQL files under `supabase/migrations/` in numeric order through the latest migration (`0028_drive_access_audit_rpc.sql`), then configure authentication and staff profiles according to [the Supabase setup runbook](docs/runbooks/01_supabase_setup.md). Verify migrations, approval workflow, reporting, Realtime, task/ticket linkage, staff administration, released-history capture, Drive audit writes, and RLS behavior before using a project with real firm data. No owner Supabase credentials are present here, so migrations and live RLS/storage behavior have not been applied or verified.

Never put a service-role key, database password, mailbox password, or Google service credential in `.env`, the desktop executable, or source control. The `.env` file is ignored by Git; `.env.example` contains placeholders only.

### Optional Gate Worker and n8n

The headless worker is started separately from the desktop application:

```powershell
uv run python -m auditro.worker --help
```

The worker and n8n require protected automation-PC credentials and a configured test project. Read [n8n setup and validation](n8n/README.md) and [operations](documents/OPERATIONS.md) before importing or activating workflows. The exported workflows are not a substitute for live mailbox and Supabase validation.

## Development checks

Run the local suite and quality tools with:

```powershell
uv run python -m pytest -q
uv run ruff check .
uv run mypy --strict src/auditro
uv run bandit -r src/auditro
```

Supabase integration tests require the dedicated `AUDITOR_TEST_*` settings described in `documents/OPERATIONS.md`. They skip when those settings are missing.

## Build the Windows application

Build the PyInstaller onedir application on Windows:

```powershell
uv run pyinstaller auditro.spec --clean --noconfirm
```

The application files are written to `dist/Auditro/`, with the executable at `dist/Auditro/auditro.exe`. The Inno Setup script is `installer/auditro.iss`; installer and pilot readiness are tracked in `TASK.md`.

## Repository guide

| Path | Purpose |
|---|---|
| `src/auditro/ui/` | PySide6 desktop shell, views, and background workers |
| `src/auditro/services/` | UI-independent task, ticket, auth, client, and review services |
| `src/auditro/data/` | Supabase gateway, repositories, auth storage, and typed DTOs |
| `src/auditro/rules/`, `rules/` | Deterministic rules engine and versioned gate rules |
| `src/auditro/pipeline/` | File safety, OCR, extraction, and report output components |
| `src/auditro/worker/` | Headless Drive Gate worker |
| `supabase/migrations/` | Ordered database schema, RLS, triggers, and RPC changes |
| `n8n/` | Exported optional workflow definitions |
| `tests/` | Unit, UI, integration, and golden-rule tests |
| `documents/` | Product, architecture, operations, and task plans |
| `docs/runbooks/` | Setup, install, backup, and pilot procedures |

## Project documents

- [Product requirements](documents/PRD.md)
- [Implementation task tracker](documents/TASK.md)
- [Architecture](documents/ARCHITECTURE.md)
- [Technical reference](documents/TRD.md)
- [Rules and approval matrix](documents/RULES.md)
- [OCR pipeline](documents/OCR_PIPELINE.md)
- [Drive integration](documents/DRIVE_INTEGRATION.md)
- [Operations](documents/OPERATIONS.md)
- [Engineering conventions](documents/CONVENTIONS.md)
- [Commit instructions](documents/GITHUB.md)
