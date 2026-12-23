# ARCHITECTURE: Auditro Desktop Application (`.exe`)

Version 0.3 | Style: **Thick-client modular Python desktop app (`PySide6` `.exe`) + Supabase BaaS + optional single-PC `n8n`**

## 1. Why This Architecture

For a small accounting practice running on Windows laptops with **no Docker, no Redis, no Celery, no SQLite, and no local Ollama**:

- **Zero server to maintain for UI:** Every staff laptop runs the installed `auditro.exe` (PySide6). Pure Python rules, Excel/PDF parsing, local Tesseract OCR, and report generation run right on the laptop CPU.
- **One shared source of truth:** **Supabase (PostgreSQL + Auth + RLS + Realtime)** holds users, clients, **Master & Daily Task Lists**, tickets, rounds, findings, history, approvals, and the append-only **Admin Activity Log**.
- Passing a ticket creates an ordered approval plan for its round. Migration `0020` enforces the server-side matrix and next-role order; the desktop displays the plan and never treats a gate pass as approval.
- The synchronous data client handles normal queries. `RealtimeService` uses an async Supabase client on a background asyncio thread for ID-only events, then Qt views refetch authorized rows using the signed-in client and existing RLS.
- **Safe secret boundary:** Staff `.exe` files only contain the public Supabase URL + `anon` key. Per-user Supabase login + Row-Level Security (RLS) controls what each user can read or write.
- **Zero duplicate polling:** If 24/7 email/Drive automation is wanted, **one** free native `n8n` instance runs on one always-on PC and pushes intake records into Supabase — laptops never poll IMAP or Drive independently.
- **Zero local LLM overhead:** Optional **OpenRouter free API** runs strictly as a PII-redacted advisory helper using each user's own key in Windows Credential Manager (`keyring`).

## 2. System Context

```mermaid
flowchart LR
    subgraph Laptops["Staff & Admin Windows Laptops"]
      EXE["auditro.exe\nPySide6 + Rule Engine + OCR\n(anon key + user JWT only)"]
      KR["Windows Credential Manager\n(session + optional OpenRouter key)"]
      TS["Local Tesseract 5\n(eng + nep, offline)"]
      EXE <--> KR
      EXE <--> TS
    end

    EXE <-->|"HTTPS (Auth, PostgREST, RPC, Realtime)"| SB[("Supabase\nPostgreSQL + Auth + RLS + Realtime")]
    EXE <-->|"optional redacted HTTPS\n(advisory Info only)"| OR["OpenRouter Free API\n(:free models)"]
    EXE <-->|"OAuth / local Drive sync\n(outputs & docs)"| GD[("Google Drive\nShared Drive")]

    subgraph AutomationPC["Optional 1 Always-On PC (No Docker)"]
      N8N["n8n (native npm)\nMail/Drive triggers & replies"]
    end

    MB[("Gate Mailbox\nIMAP / SMTP")] <--> N8N
    GD <--> N8N
    N8N -->|"service_role key\n(stays on this 1 PC)"| SB
```

## 3. Runtime Components (No Docker, No Redis, No SQLite, No Ollama)

| Component | Where it runs | Responsibility | Secrets held |
|---|---|---|---|
| `auditro.exe` | Each staff & admin Windows laptop | Login, Master/Daily Task Lists, atomic Pick/Assign, Admin Activity Monitor, drag-drop Gate checker, OCR verification overlay, approvals, reports, `O2`–`O6` PDF/XLSX generation | Public Supabase URL + `anon` key only (+ user's own token & optional OpenRouter key in `keyring`) |
| **Supabase Cloud** | Managed PostgreSQL | System of record, Auth, RLS policies, atomic RPCs (`claim_task`, `approve_ticket`, `next_ticket_no`), immutable `activity_log` trigger, Realtime change broadcasts | Managed by Supabase |
| **Tesseract 5 + OpenCV** | Bundled `--onedir` (or local install) with `.exe` | Offline OCR (`eng` + `nep`), image deskew/threshold/perspective, PDF rasterization | None |
| **n8n** *(optional)* | **1** always-on office PC (`npm install -g n8n`) | Gmail intake and threaded replies (`O1`), Google Drive `Inbox/` watcher, daily task auto-generation schedule, SLA reminders/Telegram alerts | Google OAuth mailbox credential, Google SA key, Supabase `service_role` key (never distributed to staff laptops) |
| **OpenRouter** *(optional)* | Cloud API (`:free` models) | Advisory-only plain-English summary, reply draft, `Unrouted` gate suggestion (PII-redacted) | Per-user free API key in `keyring` |
| **Google Drive** | Google Workspace Shared Drive | Source documents, `GateOutput/`, `Approved/`, `Archive/` | Per-user OAuth or `n8n` SA key |

## 4. Internal Modules (Inside `src/auditro/`)

Strict dependency rule: **lower modules never import higher ones.** `rules/`, `utils/`, `ingest/`, `extract/`, and `outputs/` know **nothing** about PySide6 or Supabase — they stay 100% pure Python and unit-testable (and reusable as a headless CLI or `.exe` subcommand).

```mermaid
flowchart TB
    UI["ui/\nPySide6 Windows, Views, Dialogs,\nBBox Verification Canvas, Workers"]
    SV["services/\nTaskService, TicketService, ActivityService,\nApprovalService, ClientService, AIAdvisorService"]
    SB["data/\nSupabaseClient, AuthStore (keyring),\nRealtimeListener, Repositories"]
    CORE["core/\nconfig, logging (PII-redacted),\nexceptions, state_machine, pii_redactor"]
    AUTO["pipeline/\nsafety, ocr, ingest, extract,\noutputs (O2-O6), history_stats"]
    RU["rules/\nloader, models, engine, checks\n(100% pure, Decimal only)"]
    UT["utils/\nmoney, dates_bs, words_np, hashing"]

    UI --> SV
    UI --> AUTO
    SV --> SB
    SV --> CORE
    SV --> RU
    SV --> AUTO
    AUTO --> RU
    AUTO --> UT
    RU --> UT
    SB --> CORE
```

- **UI Threading Rule:** Never run Supabase HTTP calls, Tesseract OCR, PDF parsing, or OpenRouter calls on the PySide6 main GUI thread. Always dispatch through `QRunnable` / `QThreadPool` workers in `src/auditro/ui/workers.py` and emit Qt signals back to widgets.

## 5. Core Flow A: Master Task List → Daily Task List → Exclusive Pick / Assign

```mermaid
sequenceDiagram
    autonumber
    participant A as Admin (.exe)
    participant SB as Supabase (Postgres + RLS + Realtime)
    participant S1 as Staff 1 (.exe)
    participant S2 as Staff 2 (.exe)

    A->>SB: Create Master Task (e.g. Monthly VAT — Client ACME)
    SB-->>SB: Trigger writes activity_log (task.master_created)
    A->>SB: Click "Generate Daily Tasks" for today (BS/AD)
    SB-->>SB: RPC generate_daily_tasks(date) creates Open tasks (idempotent)
    SB-->>S1: Realtime push: new Open daily task visible
    SB-->>S2: Realtime push: new Open daily task visible

    alt Admin assigns directly
        A->>SB: RPC assign_task(task_id, staff_id=S1)
        SB-->>SB: Sets assigned_to=S1, assignment_source='admin', logs activity
    else Staff picks from Open Pool
        S1->>SB: RPC claim_task(task_id) [WHERE assigned_to IS NULL]
        S2->>SB: RPC claim_task(task_id) [clicks at same instant]
        SB-->>S1: 200 OK (assigned_to=S1, assignment_source='self_pick')
        SB-->>S2: 409 Conflict ("Already claimed by Staff 1")
    end

    SB-->>A: Realtime: Task owned by S1 + Activity Monitor entry
    SB-->>S2: Realtime: Card updates to "Picked by: Staff 1" (Pick button disabled)
```

### Task Visibility & Locking Rules
- Every active staff member sees **all Daily Task rows** for the selected day with: `task_code`, `title`, `gate`, `priority`, `due_time`, `status`, **`assigned_to_name`**, and `assignment_source` (`admin` / `self_pick`).
- **Confidential client protection:** When a user is not authorized for a client's files/Drive folder, the **task slot and owner name remain visible** (so nobody duplicates work), while attached client files, invoice data, and Drive links stay blocked by RLS/Drive ACL.
- **Admin override:** Only `admin` / `manager` can reassign an already-picked task or forcibly release it back to Open (mandatory reason logged in `activity_log`).

## 6. Core Flow B: Quality Review Gate (Inside `.exe` or via `n8n`)

```mermaid
sequenceDiagram
    autonumber
    participant J as Staff (.exe) or n8n
    participant SF as Safety + Local OCR + Extract
    participant RE as Pure Rule Engine + HistoryContext
    participant SB as Supabase Postgres
    participant OR as OpenRouter Free (Optional)
    participant S as Senior (.exe)

    J->>SF: Excel / PDF / Scan / Photo / Word
    SF->>SF: Type check, magic bytes, zip/pixel guards, hash SHA-256
    alt Scan / Photo / Scanned PDF
        SF->>SF: OpenCV preprocess + local Tesseract 5 (eng+nep)
    else Excel / Native PDF
        SF->>SF: Direct openpyxl / pdfplumber extraction
    end
    alt Low confidence or missing required field
        SF->>J: Open PySide6 Verification Overlay (zoom + bboxes)
        J->>SB: Confirm / edit values (audited in extracted_fields + activity_log)
    end
    SF->>RE: Submission + ClientContext + HistoryContext
    RE-->>J: Deterministic Findings (Blocker / Major / Minor / Info)
    opt User enabled AI Advisory + has keyring key
        J->>OR: PII-redacted finding codes / summary request
        OR-->>J: Advisory Info note / draft reply (fallback silently on 429)
    end
    J->>SB: Save ticket round + findings + O2-O6 metadata + activity_log
    SB-->>S: Realtime: GatePassed ticket appears in Review Queue
    S->>SB: RPC approve_ticket / return_ticket / waive_finding
    Note over S,SB: Final approval writes history_facts + activity_log atomically
```

## 7. Ticket & Daily Task State Machines

### 7.1 Daily Task State Machine (`core/task_state_machine.py`)

```mermaid
stateDiagram-v2
    [*] --> Open
    Open --> Assigned: Admin assigns
    Open --> Claimed: Staff self-picks (atomic)
    Assigned --> InProgress: Assignee starts
    Claimed --> InProgress: Assignee starts
    Claimed --> Open: Assignee releases (reason)
    Assigned --> Open: Admin unassigns (reason)
    Claimed --> Open: Admin unassigns (reason)
    Assigned --> Assigned: Admin reassigns (reason)
    Claimed --> Assigned: Admin reassigns (reason)
    InProgress --> WaitingReview: Linked ticket is ReadyForApproval
    WaitingReview --> InProgress: Ticket returned or needs verification
    WaitingReview --> Done: Linked ticket is Released
    InProgress --> Done: General task with completion note
    Open --> Cancelled: Admin cancels
    Assigned --> Cancelled: Admin cancels
    Done --> [*]
    Cancelled --> [*]
```

Migration `0023` links a gate task and its ticket in the same transaction as the source-backed submission. Ticket status changes move the task between `InProgress`, `WaitingReview`, and `Done`; a completion guard rejects direct gate-task completion before ticket release. General task completion stores a required note through the audited transition RPC.

### 7.2 Gate Ticket State Machine (`core/state_machine.py`)

Retains the proven deterministic states: `Submitted` → `Unrouted` / `Rejected` / `Ingesting` → `Unreadable` / `Extracting` → `NeedsVerification` → `AutoChecking` → `Returned` / `GatePassed` / `Error` → `SeniorReview` → `ReturnedBySenior` / `AwaitingFinalApproval` → `Approved` → `Released` / `Cancelled`.

- Every transition is defined declaratively in one Python table with guard functions.
- Transitions persisted to Supabase via RPCs that validate the current state and apply updates atomically. Final approval moves the ticket to `Approved`; the senior release transition writes released bill invoice and item-rate `history_facts` plus ticket activity in the **same PostgreSQL transaction**.

## 8. Rule Engine Design

- Identical pure engine design: YAML rule files (`rules/<gate>/ruleset.yaml` + `rules/params/fy_2083_84.yaml`) loaded via `yaml.safe_load` + Pydantic v2 into an immutable `RuleSet`.
- Pure & deterministic: zero Supabase, network, file, clock, or Qt imports inside `src/auditro/rules/`.
- Money uses `Decimal` end-to-end. No `eval`, no `exec`, no AI inside rule evaluation.
- Can run **locally inside `auditro.exe`** for instant feedback (even while checking drafts before uploading), then persist results to Supabase.

## 9. Optional `n8n` Automation Design (Single PC, No Docker)

Instead of embedding mail/Drive pollers inside every laptop's `.exe`:
- Install n8n free Community Edition natively on **one** always-on PC (`npm install -g n8n`).
- Workflows:
  1. **Mail Intake:** Gmail trigger (`#bill client:<CODE>` in the current phase) validates company-domain and Google Authentication-Results signals, then inserts and binds one idempotent intake request. The M14 Python worker checks the file and writes the ticket/round; n8n sends the saved reply in the original thread through a leased outbox.
  2. **Drive Intake:** Google Drive trigger watching `Inbox/<gate>/` records an intake event and pinned file metadata; the shared Python services perform file validation and gate evaluation.
  3. **Daily Task Scheduler:** Cron at `08:00 Asia/Kathmandu` calling Supabase RPC `generate_daily_tasks(today)`.
  4. **SLA & Reminders:** Checks overdue/idle `Daily Tasks` and `SeniorReview` tickets → sends email / Telegram alert.
  5. **Threaded Reply (`O1`):** Claims a completed request from the durable Supabase outbox, uses Gmail Thread Reply against the stored thread/message IDs, and records the sent message ID. A stable request marker makes send retries idempotent.

M14-T1 through M14-T4 now have local intake, authorization, worker, and Gmail workflow definitions. The Gmail workflows remain unvalidated against an n8n instance, mailbox, or Supabase project. n8n never downloads client files, invokes a shell command, or decides pass/fail; it only validates mail and orchestrates the shared Python worker/result path.

## 10. Security & Cross-Cutting Concerns

| Concern | Approach |
|---|---|
| AuthN | Supabase Auth (email/password or Google OAuth PKCE via system browser); tokens in Windows Credential Manager (`keyring`) |
| AuthZ | Supabase **Row-Level Security (RLS)** on every table + UI role gating (`junior`, `senior`, `manager`, `partner`, `admin`, `can_approve_rules`) |
| `.exe` Secrets | **Zero** `service_role` key, DB password, SA key, or mailbox password inside `.exe`; only public Supabase URL + `anon` key |
| Audit / Admin Monitor | Append-only `activity_log` (Postgres trigger + RLS disallow `UPDATE`/`DELETE`) |
| Optional AI Privacy | `core/pii_redactor.py` strips PAN, amounts, emails, phones, names before calling OpenRouter; user opt-in + per-user key in `keyring` |
| Logging | Local rotating JSON log (`%LOCALAPPDATA%\Auditro\logs\`) with `correlation_id`; no PII, amounts, or tokens |
| Time | Store UTC; show `Asia/Kathmandu` and Bikram Sambat (`YYYY-MM-DD BS`) |
| File Safety | Validate magic bytes, reject `.xlsm`/macros/executables, zip/pixel bomb limits, optional Windows Defender CLI scan (`MpCmdRun.exe`) before parsing |
| Updates | Versioned Inno Setup installer (`AuditroSetup-x.y.z.exe`) + GitHub Releases version check banner |

## 11. Architecture Decision Records (v0.3)

| ADR | Decision | Reason |
|---|---|---|
| 1 | Windows Desktop `.exe` (`PySide6`) instead of Flask web app | Matches owner preference; native split-pane OCR viewer, drag-drop files, zero web server ops |
| 2 | PyInstaller `--onedir` + Inno Setup installer | Fast launch, fewer AV false positives than `--onefile`, clean Tesseract bundling |
| 3 | Supabase (`supabase-py` + `anon` key + RLS + Realtime) | No Docker, no SQLite, no local Postgres; live shared Master/Daily Task board with safe `.exe` security |
| 4 | No Redis / No Celery | Self-use / small team scale; Supabase RPCs + Realtime + optional `n8n` replace queue brokers |
| 5 | Atomic `claim_task` RPC + shared ownership visibility | Prevents duplicate work; every staff member immediately sees who picked/was assigned each task |
| 6 | Single-PC native `n8n` for 24/7 mail/Drive glue | Prevents duplicate polling & keeps mail/Drive secrets off staff laptops |
| 7 | No Ollama; optional PII-redacted OpenRouter `:free` API | Zero RAM/disk LLM footprint; AI stays advisory-only (`Info`/drafts), never decides pass/fail |
| 8 | Local Tesseract 5 (`eng`+`nep`) | Offline, deterministic OCR for scans/photos |
| 9 | Pure `rules/` engine with `Decimal` & YAML | Unit-testable, explainable, auditable, usable offline in `.exe` |
| 10 | Immutable `activity_log` for Admin visibility | Admin sees every staff action in real time without ability to tamper |

## 12. M14 Drive Link Gate

The two entry points converge on one `intake_requests` contract and the existing Python `TicketService`; n8n only receives and replies to mail, and never runs gate rules.

```mermaid
sequenceDiagram
    autonumber
    participant App as Auditro Desktop
    participant Mail as Gate Mailbox
    participant N8N as n8n (Automation PC)
    participant DB as Supabase
    participant Worker as Headless Python Gate Worker
    participant Drive as Google Drive
    participant Gate as TicketService + Existing Rules

    App->>DB: Create idempotent app intake request with signed-in actor
    Mail->>N8N: Subject #gate client:CODE and Drive link
    N8N->>N8N: Validate company-mail envelope and deduplicate message ID
    N8N->>DB: Insert idempotent email intake request
    Worker->>DB: Claim one pending request atomically
    Worker->>DB: Verify active profile, client membership and gate
    Worker->>Drive: Resolve link and read file metadata under client folder
    Drive-->>Worker: File ID, parent, revision, size and bytes
    Worker->>Gate: Run the same safety, extraction, history and rule services
    Gate-->>DB: Persist ticket/round, findings, pinned source and reply text
    App->>DB: Load findings or NeedsVerification state
    N8N->>DB: Read completed reply payload
    N8N->>Mail: Send reply in the original thread
```

### Identity, privacy, and state rules

- App requests use the current Supabase JWT and the signed-in user's Drive OAuth. Mail requests require a verified company-mail envelope, an exact active `profiles.email` / `profiles.google_email` match, and an explicit client membership.
- Both entry points accept only canonical Google Drive and Google Docs/Sheets/Slides links. Resolve file metadata through Drive API; verify the file is inside the requested client's configured Shared Drive folder and pin file ID, parent, head revision, checksum, modified time, and local SHA-256 before evaluation.
- The worker repeats authorization checks before downloading. `service_role` and service-account credentials remain on the one automation PC. n8n makes no shell/Execute Command call.
- Intake request keys and worker claim tokens are unique/atomic. Worker retries resume the request and cannot create duplicate tickets. Corrected submissions create a new round on the existing non-final ticket.
- A passing rule result remains pending senior/partner approval. Low-confidence required values enter the existing app verification flow. Unknown sender, wrong client/folder, unavailable file, unsupported type, and unsafe file return specific safe codes without disclosing another client's data.
- Request, ticket, task, and notification events use the append-only activity log. Logs and email responses never include raw document contents, PANs, amounts, tokens, or private Drive URLs.

## 13. M14 Desktop Workflow Additions

- Compliance deadlines and pending-document requests are Supabase records scoped by client access. M14-T7 adds manual BS deadline configuration with an approval source, status calculation, and reasoned manager completion; no tax calendar or holiday is inferred. M14-T8 adds an audited request lifecycle and a reminder draft copied by staff into the configured mail workflow. Owner-project RLS/RPC validation and confirmed firm dates/mail setup are still required.
- Batch checking is a coordinator over the same per-file pipeline with a maximum of 50 bills, per-file outcomes, cross-batch duplicate detection, and no duplicate ticket submission.
- `QSystemTrayIcon`, `Ctrl+K`, and `QFileSystemWatcher` are desktop adapters over existing services. They do not bypass RLS or invoke rules on the GUI thread. Watch-folder arrival prompts a check and never submits automatically.
- M14-T12 implements a debounced Ctrl+K command palette over authenticated, RLS-scoped client, ticket, and submission tables. Results route to existing client/ticket screens; query values are not logged. Live query and role validation remains pending.
- Daily Task comments use the existing `task_comments` table with assignee/manager RLS, an append-only RPC, and body-free activity summaries. Timers use audited server records. Leave handover uses one row-locking RPC and an all-or-nothing activity trail.
- M14-T14 stores task timer sessions in UTC through atomic RPCs, permits one active session per staff member, and displays logged minutes beside the Master Task estimate. Only the assigned staff member can start or control the timer; manager report aggregation and live SQL validation remain open.
- M13-T5 Reports queries tasks by AD date, client, and assignee, and tickets by Kathmandu calendar date, client, and submitter. It aggregates overdue/unstarted tasks, timer totals vs Master Task estimates, first-pass rate, rounds, failed rules, and current ticket-state age from `tickets.updated_at`. Historical time in every prior ticket state still needs an append-only transition source.
- M12-T7/M13-T10 upload the selected source into a private client/uploader folder and use migration `0019` to atomically link the document, OCR pages, extracted fields, findings, and serialized bill submission to one ticket round. Ticket Review opens stored evidence and reuses the same `TicketService` before appending corrections as a later round. Migration `0024` stages and attaches worker evidence; owner-project Storage/RLS validation remains open.
- M13-T3 validates Drive file ancestry against the selected client, pins revision/MD5, and Ticket Review warns if current metadata differs. Check File creates or reuses the client's `GateOutput` folder and uploads new files without update/overwrite calls; completed files are skipped when retrying a partial upload. Migration `0028` restricts direct audit-table access and records Drive actions through an active-staff RPC into `drive_access_log` and body-free `activity_log`. OAuth, Shared Drive ACL, and owner-project RLS behavior remain unverified.
- M14-T15 previews every non-final task assigned to one absent staff member, lets Admin choose replacement owners per task, and applies migration `0018` as one locked transaction with an audit event for each reassignment.
- M14-T10 adds a per-user `QSystemTrayIcon` notification preference and opens the matching task/ticket when a staff member clicks a notification. Current notifications are emitted when Daily Tasks or Ticket Review refreshes and from an async authenticated Realtime bridge; owner-project permissions and delivery remain unverified in M12-T8.
