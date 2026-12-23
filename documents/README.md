# Auditro — Quality Review Gate & Task Workspace (Desktop `.exe`)

Version 0.3 | Platform: **Windows Desktop Application (`.exe`)** | Stack: **Python 3.12 + PySide6 + Supabase + n8n + Tesseract 5 + OpenRouter (optional)**

Working documents for building **Auditro**, a Windows desktop application for a Nepal accounting and bookkeeping practice combining:

1. **Quality Review Gate** — deterministic, rule-based checking for `#bill` (and later `#vat`, `#tds`, `#ledger`, `#bank`, `#payroll`, `#itr`, `#mail`) with local Tesseract OCR, history comparison, approvals, and `O1`–`O6` outputs.
2. **Master & Daily Task Management** — admin-managed Master Task List, Daily Task Board, admin assignment or staff self-picking with **exclusive locking & shared visibility** (once assigned or picked by one staff member, everyone sees who owns it and nobody can double-pick it).
3. **Admin Activity Visibility** — append-only activity & audit log showing every staff action across tasks, tickets, OCR edits, waivers, and approvals in real time.
4. **Firm Workflow Control** — BS compliance deadlines, pending client documents, batch checking, task comments, timers, leave handover, global search, and safe Windows notifications.
5. **Drive Link Gate** — app and company-email entry points for a Drive file, processed by one shared Python gate pipeline and ruleset.

## Hard Constraints (v0.3 Architecture)

- **Windows Desktop `.exe`** packaged with **PyInstaller (`--onedir`) + Inno Setup**. No web server, no browser frontend, no Flask/Jinja2/HTMX/Next.js.
- **No Docker.** All tools and dev workflows run natively on Windows/OS.
- **No SQLite.** **Supabase (PostgreSQL + Auth + RLS + Realtime)** is the single database.
- **No Redis and no Celery.** Supabase Realtime + Postgres RPC/triggers + optional **n8n** replace queues and schedulers.
- **No Ollama.** Zero local LLM RAM/storage footprint.
- **Free Optional AI via OpenRouter (`:free` models):** strictly **advisory-only** (`Info` notes, summaries, reply drafts, gate suggestions), **PII-redacted before sending**, using each user's own free key stored in Windows Credential Manager (`keyring`). All VAT/PAN/arithmetic/BS-date checks remain **100% deterministic Python `Decimal` rules**.
- **Security in distributed `.exe`:** Staff `.exe` holds **ONLY** the Supabase project URL and public `anon` key. **Never** embed the Supabase `service_role` key, raw Postgres password, Google service account key, or mailbox password inside the `.exe`.

## Reading Order

| # | File | What it answers |
|---|------|-----------------|
| 1 | `PRD.md` | What are we building? Users, Master/Daily tasks, Gate workflows, user stories, acceptance criteria |
| 2 | `ARCHITECTURE.md` | Desktop `.exe` + Supabase RLS + single-PC n8n architecture, flows, state machines, module boundaries |
| 3 | `TRD.md` | Exact tech stack, repository layout, Supabase SQL schema & RLS/RPCs, PySide6 UI, PyInstaller packaging, testing |
| 4 | `RULES.md` | Rule YAML format, check types, `#bill` rule set, history checks, approval matrix |
| 5 | `OCR_PIPELINE.md` | Local Tesseract 5 pipeline (PDF, scan, photo, Excel, Word) and `O1`–`O6` outputs |
| 6 | `DRIVE_INTEGRATION.md` | Google Drive Shared Drive folders, access checks, pinning, and n8n Drive watcher |
| 7 | `HISTORY_REFERENCE.md` | Deterministic history checks against approved past data |
| 8 | `OPERATIONS.md` | Running the `.exe`, Supabase backups/monitoring, single-PC n8n, releases, auto-update, runbooks |
| 9 | `CONVENTIONS.md` | Engineering rules for humans and coding agents |
| 10 | `TASK.md` | Milestone-by-milestone build plan (`M0` → `M14`) with frozen Core vs UI contracts |
| 11 | `GITHUB.md` | Git commit message and staging rules |

## Build Order (Milestones)

| Milestone | Outcome | Done when |
|-----------|---------|-----------|
| M0 Skeleton & Packaging | Python 3.12 (`uv`), PySide6 shell, settings/keyring, PyInstaller smoke `.exe` | `auditro.exe` launches cleanly to Login window; CI green |
| M1 Supabase Core, Auth & Admin Activity | Supabase SQL schema + RLS + Auth sign-in + immutable `activity_log` + Admin Activity Monitor | Staff sign in safely via `anon` key + RLS; admin sees live activity log |
| M2 Master & Daily Task Lists | Master Task CRUD, Daily Task generation, assign & atomic self-pick with shared visibility + Realtime | Claiming a task locks it atomically; all other staff immediately see owner |
| M3 Pure Rule Engine & `#bill` Rules | YAML loader, pure `Decimal` checks, `#bill` Excel template & golden tests | `#bill` rules pass all golden tests; ≥90% coverage on `rules/` |
| M4 Local Bill Checker UI & `O2`–`O6` Outputs | Drag-and-drop local check screen in `.exe`, findings table, PDF/XLSX/annotated/certificate export | Staff can drop `#bill` Excel/PDF and export reports directly from `.exe` |
| M5 OCR Pipeline & Verification Screen | Local Tesseract 5 (`eng`+`nep`), preprocessing, extraction, confidence, PySide6 bbox overlay | Scans/photos become verified `Submission` with edit audit |
| M6 History, Waivers & Approvals | Immutable `history_facts`, `HIST-01`..`13`, waivers, approval matrix | Approved tickets write history atomically; multi-step approvals enforced |
| M7 n8n Automation Glue & Drive Intake | Single-PC n8n templates, daily scheduling, Drive access and mail reply integration | Gate intake is processed by Python services; M14 completes the authenticated request/worker path |
| M8 Optional OpenRouter AI Helper | PII-redacted advisory helper (`Info` summary, reply draft, gate suggestion) using `keyring` | Works gracefully on 429/offline; never modifies pass/fail |
| M9 Packaging, Auto-Update & Pilot | Inno Setup installer, release checklist, backup/restore drill, pilot with staff & clients | Installer works on clean Windows laptops; pilot metrics reviewed |
| M10 Additional Gates Expansion | `#vat`, `#tds`, `#ledger`, `#bank`, `#payroll`, `#itr`, `#mail` | Each gate has rules, fixtures, profiles, and senior sign-off |
| M11 Desktop UX & Release Readiness | Light desktop workspace, Supabase validation, clean install & pilot sign-off | UI polish is complete; live validation awaits owner-provided Supabase configuration |
| M12 Online Workflow Completion | Firm-wide task catalogue, assignment, routing, guarded review actions, and atomic ticket submission | Managers maintain daily work and reviewers use role-checked actions; live RPC validation awaits Supabase configuration |
| M14 Drive Link & Workspace Features | Shared app/email Drive Link Gate, compliance calendar, pending documents, batch checking, tray alerts, task comments, global search, scanner watch, task timing, and leave handover | Each feature has an approved task, passing regression checks, and owner-provided Supabase/Drive/mail validation where required |

The owner approved M14 Phase 1. Most feature code and local regressions are implemented; live Supabase, Drive, Gmail, n8n, and Windows behavior is reported only after validation in the relevant owner environment. `TASK.md` lists the current 29 open Task IDs, separates local code gaps from project-dependent acceptance, and records the exact migration/feature Done When criteria.

## Note on Previous Web Prototype

The earlier Flask/Jinja2/HTMX web prototype (`M0`–`M1`) was removed during the pivot to this desktop `.exe` architecture. It remains recoverable in git history at commit `6c810a3` if reference is ever needed.
