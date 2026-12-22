# Auditro

Auditro is a Windows desktop workspace for accounting teams. It brings daily work assignment, deterministic document checks, ticket review, and an auditable activity history into one PySide6 application.

The application is built with Python 3.12 and PySide6. Supabase provides shared data, authentication, row-level security, and realtime updates. Local file checks use Python rules and document-processing tools. Optional n8n workflows and a headless Python worker support Drive and company-email intake.

## Project status

The repository contains working application code, tests, migrations, and exported workflow definitions. Some end-to-end workflows and all owner-project validation are still outstanding. See [TASK.md](documents/TASK.md) for the task-by-task status and acceptance criteria.

| Area | Current status |
|---|---|
| Desktop shell, task workspace, rule engine, tickets, client catalogue, and core review screens | Implemented milestones are recorded in `TASK.md`; see the M13 backlog for incomplete end-to-end connections. |
| Live Supabase workspace and clean Windows pilot | Pending owner Supabase settings, live role/RLS checks, and a clean-machine pilot. |
| Ticket to OCR verification, full multi-format intake, approval escalation, and remaining reporting links | Tracked as open M12/M13 tasks. |
| Drive Link Gate | M14-T1 through M14-T4 have local implementation work. Live Supabase, Drive, Gmail, and n8n checks remain pending. The worker currently checks XLSX bills; scan support depends on multi-format intake. |
| Daily Task comments | Local UI, service, migration, and tests are implemented in M14-T11. Live Supabase validation remains pending. |
| Other M14 workspace features | Desktop link check, compliance calendar, document requests, batch checking, tray notifications, search, watch folder, time tracking, and leave handover remain open tasks. |

Passing local tests does not establish live Supabase, Google Drive, Gmail, n8n, or installer behavior. Record actual validation results in `TASK.md` before marking those tasks complete.

## Main capabilities

- **Master Tasks and Daily Tasks:** maintain recurring work templates, generate dated tasks, assign work, and let staff pick open tasks with atomic ownership.
- **Quality Review Gate:** run deterministic rules against supported bill inputs, view findings, and persist ticket submissions when connected to Supabase.
- **Review workflow:** browse tickets and rounds, verify fields where connected, and use role-controlled approval actions.
- **Activity history:** review and export scoped staff activity.
- **Client catalogue:** maintain client and service records through the service layer.
- **Task comments:** post append-only comments on Daily Tasks as the assignee or an Admin/Manager.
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

### Supabase setup

Use a dedicated development or test project. Apply the SQL files under `supabase/migrations/` in numeric order, through `0014_daily_task_comments.sql`, then configure authentication and staff profiles according to [the Supabase setup runbook](docs/runbooks/01_supabase_setup.md). Verify migration and RLS behavior before using a project with real firm data.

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
