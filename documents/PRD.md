# PRD: Auditro — Quality Review Gate & Task Workspace (Desktop `.exe`)

Version 0.3 | Status: Active | Owner: Partner (product), Senior (rules), Admin (tasks & ops)

## 1. Problem

An accounting and bookkeeping team manages recurring client work (bills, VAT, TDS, ledgers, bank reconciliations, payroll, ITR, client mail). Without one desktop workspace:

1. **Task chaos & duplicate work:** Staff don't know which daily task is unassigned, who already picked a task, or what the admin expects today. Admin cannot easily see all staff activity in one place.
2. **Repeat compliance errors:** Wrong VAT, missing PAN, skipped invoice numbers, and vague descriptions reach seniors, clients, or the tax office.
3. **Inconsistent review & no history:** Feedback is scattered across email/chat and not recorded against each client's past approved work.

## 2. Vision

A lightweight **Windows desktop `.exe` application (Auditro)** installed on every staff laptop and backed by **Supabase (PostgreSQL + Auth + RLS + Realtime)**:

- **Admin** controls the **Master Task List**, generates/assigns the **Daily Task List**, and sees **all staff activities live**.
- **Staff** view today's **Daily Task List**, **pick unassigned tasks** (locked atomically so no two staff pick the same task, while everyone clearly sees who owns each task), run **deterministic Quality Review Gate checks** directly on Excel/PDF/scan/photo files, verify uncertain OCR fields visually, and submit through senior/partner approvals.
- Optional **n8n** (running free and natively on **one** always-on PC) handles 24/7 email and Google Drive intake/replies without putting secrets inside staff `.exe` installers.
- Optional **OpenRouter free API** (PII-redacted, per-user key in Windows Credential Manager) provides **advisory-only** summaries, gate suggestions, and draft replies — zero local LLM storage/RAM required.

## 3. Goals

- **G1 (Desktop-first `.exe`):** Native Windows app built with Python 3.12 + PySide6, packaged with PyInstaller (`--onedir`) + Inno Setup. No Docker, no Redis, no Celery, no SQLite, no local Ollama.
- **G2 (Master & Daily Task Visibility):** Admin manages a Master Task List and Daily Task List. Admin can assign tasks OR let staff pick from the open pool; **once assigned or picked by one staff member, all other staff see who owns it and cannot double-claim it**.
- **G3 (Admin Activity Visibility):** Admin has a real-time, immutable activity feed of every staff action across tasks, tickets, files, OCR edits, waivers, and approvals.
- **G4 (Zero-Error Automated Gate):** Catch mechanical and compliance errors deterministically using Python `Decimal` rules before senior review.
- **G5 (Any File In, Verified Out):** Accept Excel templates, native PDFs, scans, phone photos, Word, and Google Docs using local Tesseract 5 OCR (`eng` + `nep`) with confidence scoring and visual human verification.
- **G6 (History-Aware Review):** Compare every submission against the same client's approved past data (`HISTORY_REFERENCE.md`).
- **G7 (Cloud-Synced, Secret-Safe):** Shared Supabase Postgres with per-user login and Row-Level Security (RLS) so **no master DB password or `service_role` key exists inside the `.exe`**.
- **G8 (Zero-Cost Optional Automation & AI):** Optional single-PC native `n8n` for email/Drive polling and replies; optional PII-redacted OpenRouter free API for advisory notes only.
- **G9 (Rules as Data):** YAML rules owned by seniors, versioned in git/Supabase, tested with golden fixtures.

## 4. Non-Goals (v0.3)

- No Docker, Redis, Celery, SQLite, or browser/SPA web frontend.
- No local LLM (Ollama) installation or GPU requirement.
- **No AI pass/fail decisions.** OpenRouter can never override a rule result or compute VAT/PAN/totals.
- No handwriting recognition (handwritten files route to manual senior review).
- No direct filing to IRD portals.
- No client-facing portal (internal firm staff only).
- No cross-client benchmarking or cross-client data exposure to OpenRouter.

## 5. Users & Roles

| Role | Primary Needs |
|---|---|
| **Junior Accountant** | See Daily Task List, pick open tasks, see who owns other tasks, run `#bill` checks before review, fix findings, verify OCR fields |
| **Senior Accountant** | Review clean `GatePassed` tickets, approve/return, inspect OCR edits, waive eligible history findings, manage clients & rules |
| **Manager** | Monitor Daily/Master task progress, queue health, turnaround/quality reports, CSV export, approve escalated steps |
| **Partner** | Final approval for high-value/high-risk work, full control & audit trail visibility |
| **Administrator** | Manage users/roles, maintain **Master & Daily Task Lists**, assign/reassign/release tasks, monitor **all staff activities** live |

## 6. Scope

### 6.1 MVP (Core Desktop `.exe` + `#bill`)
- Windows `.exe` installer with Supabase Auth login & role-aware sidebar.
- **Admin Activity Monitor** (append-only activity log, filters by staff/date/action/entity, live Realtime updates).
- **Master Task List** (CRUD, client, gate, priority, due date BS/AD, recurrence, checklist, active/archived).
- **Daily Task List** (generated from Master + ad-hoc, Open Pool vs Assigned/Picked vs In Progress vs Waiting Review vs Done).
- **Exclusive Task Assignment & Self-Pick** (atomic lock + visible assignee badge for all staff + admin reassign/release).
- **Pure `#bill` Rule Engine** (`PARSE-001..003`, `BILL-001..026`, Excel template + golden tests).
- **Local Drag-and-Drop Checker** in `.exe` + `O2`–`O6` PDF/XLSX/annotated/certificate outputs.
- **Local Tesseract 5 OCR (`eng`+`nep`)** + split-pane PySide6 **Verification Overlay** screen.
- **History Store & Checks** (`HIST-01`..`13`, waivers, learning mode, legacy backfill).
- **Approvals Workflow** (approval matrix, no self-approval, atomic history write on `Approved`).
- **Clients & Service Catalogue** CRUD + **Rules Viewer / Dry Run** screen.
- **Reports & CSV Export** (first-pass rate, avg rounds, most-failed rules, time-in-state, staff task completion).
- **Single-PC Optional n8n Workflows** for Gmail/IMAP + Google Drive polling and threaded replies (`O1`).
- **Optional OpenRouter Free AI Helper** (per-user key in `keyring`, PII-redacted, advisory `Info` only).

### 6.2 Next (`M10`)
`#vat`, `#tds`, `#ledger`, `#bank`, `#payroll`, `#itr`, `#mail`.

## 7. User Stories & Acceptance Criteria

### US-1 Sign in securely from desktop `.exe`
- **AC1:** Staff sign in with Supabase Auth inside the `.exe`; session tokens are stored securely in Windows Credential Manager (`keyring`).
- **AC2:** The `.exe` contains **only** the public Supabase URL and `anon` key.
- **AC3:** Disabled (`is_active = false`) accounts are immediately blocked by Supabase RLS and signed out.

### US-2 Master Task List (Admin)
- **AC1:** Admin/Manager can create, edit, pause, or archive Master Tasks with: title, description, client, gate (`bill`, `vat`, …, `general`), priority (`low`, `medium`, `high`, `urgent`), recurrence (`none`, `daily`, `weekly`, `monthly`, `quarterly`, `annual`), due day/date (BS/AD), estimated minutes, and default assignee (optional).
- **AC2:** Every Master Task creation, edit, or archive writes an entry to `activity_log`.
- **AC3:** Admin can generate a Daily Task List for any date (BS/AD) in one click without duplicating already-generated tasks (idempotent by `(master_task_id, task_date_ad)`).

### US-3 Daily Task List — Assign, Pick & Exclusive Visibility
- **AC1:** Staff see the Daily Task List for today (or any selected date), grouped or filterable by: **Open (Unassigned)**, **My Tasks**, **Assigned/Picked by Others**, **In Progress**, **In Review**, **Done**.
- **AC2:** Admin can assign any task to a specific staff member, reassign it, or release it back to Open.
- **AC3:** Any active staff member can click **Pick Task** on an Open task. Claiming uses an atomic Supabase RPC (`claim_task`) with `WHERE assigned_to IS NULL` — if two staff click simultaneously, **exactly one succeeds** and the second receives `"Already claimed by <Name>"`.
- **AC4:** **Shared Visibility Rule:** Once a task is assigned by admin or picked by Staff A, **every other staff member immediately sees `"Assigned to: <Name>"` or `"Picked by: <Name>"` plus current status** (updated live via Supabase Realtime + manual Refresh). Confidential client attachments/files remain protected by Drive ACL / RLS.
- **AC5:** A staff member can release their own claimed task back to the Open pool with a mandatory note (audited), or mark it `In Progress` → `Submitted for Review` → `Done` (linked to a Gate Ticket when the task has a gate).

### US-4 Admin Activity Visibility
- **AC1:** Admin has a dedicated **Activity Monitor** screen showing a chronological feed of all staff actions: sign-in/out, task created/assigned/picked/released/completed, ticket created, file checked, OCR edit, finding waived, approved/returned/released, client/rule edited, AI advisory call.
- **AC2:** Filterable by staff user, date range (BS/AD), client, action type, and entity type; exportable to CSV.
- **AC3:** `activity_log` is **append-only** (RLS + DB trigger forbid `UPDATE` and `DELETE` from app users).

### US-5 Local & Automated Gate Submission (`#bill`)
- **AC1:** Staff can drag-and-drop an Excel template, PDF, scan, photo, or Word file directly into the `.exe` **Check File** screen, pick a client & gate (or auto-classify), and run rules immediately.
- **AC2:** When single-PC `n8n` is enabled, emails (`#bill` + `client:<CODE>`) and Google Drive `Inbox/<gate>/` drops automatically create tickets in Supabase that appear inside every authorized `.exe`.
- **AC3:** Findings are grouped by severity (`blocker`, `major`, `minor`, `info`) with rule ID, message, fix hint, location/cell/page, Wiki reference, confidence score, and round diff (`new`, `still_open`, `resolved`).

### US-6 Resubmission & Rounds
- **AC1:** Resubmitting creates a new round linked to the same ticket (`QG-<BS_YEAR>-<0000>`). Previous rounds remain viewable.
- **AC2:** Resubmission on an `Approved` or `Released` ticket is refused.

### US-7 Local OCR & Visual Verification
- **AC1:** Native Excel/CSV and native-text PDFs bypass OCR. Scans, photos, HEIC, and mixed PDFs run local Tesseract 5 (`eng` + `nep`) with preprocessing.
- **AC2:** Required fields below `0.70` confidence (or missing) move the ticket to `NeedsVerification`.
- **AC3:** The PySide6 **Verification Screen** shows the page image with zoom/pan + color-coded bounding boxes on the left and editable fields on the right. Every edit logs `value_ocr`, `value_final`, actor, and timestamp.
- **AC4:** Seniors see an **"Edits since OCR"** panel highlighting edits that flipped a failing rule to passing.

### US-8 History-Based Review & Waivers
- **AC1:** Only `Approved` work writes to `history_facts` (atomically inside approval RPC).
- **AC2:** Checks `HIST-01`..`13` detect gaps, exact/fuzzy duplicates, rate drift, outliers, new counterparties, changed PAN, recurring omissions, regressions, and repeat errors.
- **AC3:** Seniors can waive history-based Major/Minor/Info findings with mandatory reason and optional expiry. Arithmetic/identity/exact-duplicate Blockers cannot be waived.

### US-9 Approvals, Outputs & Reports
- **AC1:** Approval matrix determines required steps (`senior`, escalated `manager`/`partner`). Submitter cannot self-approve; same person cannot approve twice.
- **AC2:** Generate outputs `O2`–`O6` directly from the `.exe` (findings PDF, extracted XLSX, annotated source PDF/PNG, searchable PDF/A, gate certificate PDF) and optionally upload to Google Drive `GateOutput/`.
- **AC3:** Reports screen (Manager+) covers task completion by staff, SLA/idle tasks, gate first-pass rate, avg rounds, most-failed rules, and time-in-state; CSV export.

### US-10 Optional OpenRouter Free AI Helper
- **AC1:** Disabled until the user enters their own free OpenRouter API key in **Settings** (stored in Windows Credential Manager via `keyring`) and toggles AI Advisory ON.
- **AC2:** Before sending any prompt, a local **PII Redactor** strips PANs, bank numbers, emails, phone numbers, client legal names, and exact invoice raw text unless explicitly approved.
- **AC3:** AI output is always labeled **`AI Advisory (Info — verify manually)`** and can never change a rule verdict, severity, or ticket pass/fail state.
- **AC4:** Network errors, timeouts, or `429` rate limits show a non-blocking warning and never block checking, saving, or approvals.

### US-11 Drive Access Control & Privacy
- **AC1:** Staff see client attachments/Drive links only when authorized (RLS + Drive permission check).
- **AC2:** Never create public Drive share links.
- **AC3:** Logs contain IDs/codes/event types only — never PANs, names, amounts, or file contents.

## 8. Success Metrics (Pilot)

| Metric | Target |
|---|---|
| Duplicate task claims (two staff doing same daily task) | **Zero** |
| Admin visibility latency for staff actions | ≤ 5 seconds via Realtime |
| First-pass rate on `#bill` | ≥ 60% by month 3 |
| Average rounds per ticket | ≤ 2 by month 3 |
| Billing errors found after approval | Zero |
| Local Excel `#bill` rule check time | < 2 seconds |
| OCR field accuracy (200+ doc corpus) | Per `OCR_PIPELINE.md §14` |
| History false-alarm rate (calibrated) | ≤ 20% |
| `.exe` cold startup time (without OCR load) | ≤ 4 seconds |

## 9. Open Decisions to Confirm

1. **Non-owner visibility of task details:** When Staff B sees a task assigned/picked by Staff A, should Staff B see the **full task title + client code**, or hide sensitive client names for clients Staff B isn't on (e.g., show `Client-Masked` + `Picked by: Staff A`)? Default in v0.3 spec: show task title, code, gate, status, and assignee name to all active staff; restrict attached client documents by Drive/client team ACL.
2. **Master task recurrence timezone:** Confirm Daily Task auto-generation runs on **Asia/Kathmandu** (`UTC+05:45`) calendar date and skips Saturdays / public holidays (configurable).
3. **Tax & approval thresholds:** Confirm all `CONFIRM` parameters in `rules/params/fy_2083_84.yaml` and `rules/approval_matrix.yaml` before pilot (`M9`).
4. **OpenRouter data policy:** Partners confirm whether sending even redacted error summaries to OpenRouter `:free` models is permitted for client work.
