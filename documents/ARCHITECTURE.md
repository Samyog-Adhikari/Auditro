# Architecture: Quality Review Gate

Version 0.2 | Style: modular monolith (one Flask codebase, separate worker processes)

## 1. Why a modular monolith

A small team, a single office server, and a need for reliability over scale. One codebase with clear internal modules is easier to build, test, back up and operate than microservices. Boundaries between modules are kept clean so any module can be split out later if needed.

## 2. System context

```mermaid
flowchart LR
    J[Junior staff] -- email #tag + files --> M[(Gate mailbox\nIMAP/SMTP)]
    J -- drop files --> GD[(Google Drive\nShared Drive)]
    M <--> G[Gate Service\nFlask + Workers]
    GD <--> G
    G <--> DB[(PostgreSQL)]
    G <--> R[(Redis)]
    G --> FC[(Encrypted working\ncopies)]
    S[Senior / Manager / Partner] -- browser, Google sign-in --> G
    G -- replies + notifications --> M
    G -- outputs --> GD
    W[Wiki] -. rule references .-> G
    V[Vaultwarden] -. holds service account key,\nmailbox and DB secrets .-> G
```

## 3. Containers (runtime processes)

```mermaid
flowchart TB
    subgraph Host[Office server - Docker Compose, 24/7]
      P[Caddy proxy\nHTTPS, LAN/VPN only]
      WEB[web: Gunicorn + Flask\ndashboard, API, verification UI]
      WK[worker: Celery\nmail, drive, rules, notify queues]
      OW[ocr-worker: Celery\nsandboxed, no network, limits]
      AV[clamav]
      BT[beat: scheduler]
      PG[(PostgreSQL 16)]
      RD[(Redis 7)]
      FS[(Encrypted volume\nworking copies)]
      BK[backup: restic + pg_dump]
    end
    P --> WEB
    WEB --> PG
    WK --> PG
    WK --> RD
    WK --> AV
    WK --> FS
    OW --> FS
    OW --> RD
    BT --> RD
    BK --> PG
    WK <--> MB[(Mailbox)]
    WK <--> GA[(Google Drive API)]
    HB[External heartbeat monitor] -.-> WK
```

| Container | Responsibility |
|-----------|----------------|
| proxy | TLS, only service exposed (LAN or VPN) |
| web | Dashboard, REST API, Google sign-in, verification screen, rule dry run |
| worker | Poll mail and Drive, access checks, fetch and pin files, security checks, extraction, rule runs, history, outputs, replies |
| ocr-worker | Preprocessing and OCR only. No network, read-only root, CPU and memory limits |
| clamav | Antivirus scanning service |
| beat | Schedules mail poll, Drive poll, reminders, escalations, heartbeat, backfill |
| postgres | System of record |
| redis | Queues, locks, rate limiting |
| backup | Encrypted backups and off-site sync |

## 4. Internal modules (inside the Flask codebase)

```mermaid
flowchart LR
    subgraph app
      A[api]
      D[dashboard + verification UI]
      AU[auth\nGoogle OIDC, roles]
      MA[mailio]
      DR[drive\npoll, access, pin, write]
      SEC[safety\nclamav, type checks]
      OC[ocr\npreprocess, engine]
      EX[extract\nclassify, profiles, confidence]
      RE[rules\nloader, engine, checks]
      HI[history\nstore, backfill, context]
      TK[tickets\nstate machine, rounds]
      AP[approvals]
      CL[clients]
      OU[outputs\nO1-O6 generators]
      NT[notify]
      AL[audit]
      RP[reports]
    end
    MA --> SEC
    DR --> SEC
    SEC --> OC --> EX --> RE
    HI --> RE
    CL --> RE
    RE --> TK
    TK --> AP
    TK --> OU --> DR
    TK --> NT --> MA
    TK --> AL
    AP --> AL
    DR --> AL
    A --> TK
    D --> TK
    AU --> A
    AU --> D
    RP --> TK
```

Dependency rule: lower modules never import higher ones. `rules` knows nothing about email, Drive, OCR or HTTP. It takes a `Submission`, a `ClientContext` and a `HistoryContext` and returns `Finding` objects, so it is unit-testable without any service.

## 5. Core flow: submit and review

```mermaid
sequenceDiagram
    autonumber
    participant J as Junior
    participant IN as Mail / Drive intake
    participant DR as Drive access check
    participant SF as Safety + OCR + Extract
    participant RE as Rule Engine + History
    participant DB as PostgreSQL
    participant S as Senior

    J->>IN: Email #bill + files, or drop in Drive Inbox/bill
    IN->>DB: Record intake (idempotent by Message-ID or Drive file + revision)
    IN->>DR: Can submitter access this client folder and files?
    DR-->>IN: allow or deny (denied is logged and replied)
    IN->>DB: Create ticket + round, pin file revisions
    IN->>SF: Fetch file, virus scan, type checks
    SF->>SF: Native text or OCR, classify, extract, confidence
    alt fields need verification
        SF->>J: Link to verification screen
        J->>DB: Confirm or correct values (audited)
    end
    SF->>RE: Submission + client + history
    RE-->>DB: Findings, rule version, status
    DB->>J: Threaded reply + findings report, data workbook, annotated source in Drive
    Note over J,RE: Resubmit creates a new round until no Blocker or Major
    DB->>S: Gate passed, notify senior
    S->>DB: Approve, return, or waive exceptions
    DB->>J: Result in thread, certificate in Drive on final approval
    DB->>DB: Approved data written to history
```

## 6. Ticket state machine

```mermaid
stateDiagram-v2
    [*] --> Submitted
    Submitted --> Rejected: no access, not allowed, bad input
    Submitted --> Unrouted: no tag and classifier unsure
    Unrouted --> Ingesting: submitter picks gate
    Submitted --> Ingesting
    Ingesting --> Unreadable: virus, corrupt, protected, no text after retries
    Unreadable --> Submitted: resubmit (new round)
    Ingesting --> Extracting
    Extracting --> NeedsVerification: low confidence or missing required field
    NeedsVerification --> AutoChecking: submitter verifies
    Extracting --> AutoChecking
    AutoChecking --> Returned: Blocker or Major found
    AutoChecking --> GatePassed: none found
    Returned --> Submitted: junior resubmits (new round)
    GatePassed --> SeniorReview
    SeniorReview --> ReturnedBySenior: senior returns
    SeniorReview --> AwaitingFinalApproval: matrix needs more
    SeniorReview --> Approved: matrix satisfied
    ReturnedBySenior --> Submitted: junior resubmits (new round)
    AwaitingFinalApproval --> ReturnedBySenior: approver returns
    AwaitingFinalApproval --> Approved
    Approved --> Released: junior confirms sent to client
    Released --> [*]
    Rejected --> [*]
    Returned --> Cancelled: junior or senior cancels
    Cancelled --> [*]
    AutoChecking --> Error: repeated task failure
    Error --> AutoChecking: admin requeues
```

Transition rules live in one place (`tickets/state_machine.py`) as a table of allowed transitions with guard functions. Every transition writes an audit entry. Entering `Approved` writes the approved data to history in the same transaction.

## 7. Mail handling design

- **Single inbound mailbox**, folders: `INBOX`, `Processed`, `Rejected`, `Error`.
- **Idempotency:** unique key is `(mailbox, UIDVALIDITY, UID)` plus `Message-ID`. A mail is recorded before processing. Reprocessing a recorded mail does nothing.
- **Threading:** the outgoing reply sets `In-Reply-To` to the junior's Message-ID and `References` to the thread chain. Subject is `Re: <original subject> [QG-2083-0142]`.
- **Linking a resubmission to its ticket:** order of preference is (1) ticket ID in subject, (2) `In-Reply-To` or `References` matching a stored message ID, (3) reject with instructions.
- **Loop protection:** ignore mail with `Auto-Submitted`, `Precedence: bulk` or from the gate address. Cap replies per ticket per hour.
- **Sender trust:** allow-list by address and require `Authentication-Results` to show DKIM or SPF pass where the provider supplies it.

## 8. Rule engine design

```mermaid
flowchart LR
    Y[YAML rule files\n+ params] --> L[Loader + Pydantic validation]
    L --> C[Compiled RuleSet\nimmutable, versioned]
    SUB[Submission\nstructured data] --> RUN[Runner]
    CLI[ClientContext] --> RUN
    C --> RUN
    RUN --> CK[Check registry\nrequired, regex, arithmetic,\nsequence, lookup, custom]
    CK --> F[Findings]
```

- Rule sets are loaded at startup and on approved reload. The runner is pure and deterministic.
- Checks are registered Python functions with typed parameters. The YAML refers to them by name. There is no `eval` and no user-supplied code execution.
- Money uses `Decimal` end to end.
- History is supplied as a read-only `HistoryContext` loaded before the run (invoice register, rate history, counterparties, waivers). The engine does no queries.
- Every extracted value carries `confidence` and `source` metadata. Rules can require verified evidence (`RULES.md` Section 4.1).

## 9. Data architecture (summary)

Main aggregates: `clients`, `users`, `tickets` (with `rounds`, `submissions`, `findings`, `approvals`), `mail_messages`, `rule_sets` and `rule_versions` (metadata only; content in git), `audit_log`. Attachments stored on a volume, referenced by hash and path. Full schema in `TRD.md`.

## 10. Deployment architecture

- One host running Docker Compose, behind an online UPS.
- Access only over office LAN or VPN (WireGuard or Tailscale). The proxy is not published to the public internet.
- Outbound only to the mail provider (IMAP and SMTP over TLS) and Google APIs (HTTPS). The `ocr-worker` has no network at all.
- Backups: nightly `pg_dump` and file-volume snapshot with restic to a second disk, weekly encrypted off-site copy. Restore drill every quarter.
- Secrets (mailbox password, DB password, Flask secret key) provided as Docker secrets or an env file with strict permissions, and also stored in Vaultwarden.

## 11. Cross-cutting concerns

| Concern | Approach |
|---------|----------|
| AuthN | Session login for dashboard (Flask-Login), Argon2 password hashes, TOTP 2FA |
| AuthZ | Role-based: junior, senior, manager, partner, admin, plus Rule Approver permission |
| Audit | Append-only table, no update or delete from the app role |
| Logging | Structured JSON, correlation ID per mail and per request, no PII or amounts in logs |
| Config | Environment variables plus validated settings object |
| Time | Store UTC. Show Asia/Kathmandu. Store BS date where legally relevant |
| Failure handling | Retries with backoff, dead-letter state `Error`, admin alert email |
| Observability | `/health`, `/ready`, Prometheus metrics endpoint (optional), daily summary email to admin |

## 12. Extension points

- New gate: add `rules/<gate>/` rule files, `templates/<gate>.xlsx`, a parser in `ingest/parsers/`, and fixtures. No core change.
- New check type: add a function and register it in `rules/checks/`.
- New channel (for example Telegram or Viber notification): implement the `Notifier` interface.
- Future optional local-AI helper: sits beside the engine as a separate advisory module that can only add Info findings, never decide pass or fail. Off by default.

## 13. Architecture decision records (short)

| ADR | Decision | Reason |
|-----|----------|--------|
| 1 | Modular monolith | Small team, simple ops |
| 2 | Any file in, Excel template preferred | OCR plus rule-based extraction with confidence, human verification as safety net |
| 3 | Rules as versioned YAML in git | Reviewable, diffable, rollback, no code deploy to change a rule |
| 4 | Pure rule engine | Testable, explainable, no side effects |
| 5 | Celery and Redis | Mature, retries, scheduling |
| 6 | Server-rendered dashboard with HTMX | No separate frontend build, fewer moving parts |
| 7 | PostgreSQL | Transactions, constraints, JSONB for findings payloads |
| 8 | Reply by email as primary channel | Zero training for juniors |
| 9 | Google Drive as document store, Drive ACL as source of truth | Single permission model, no duplicate access lists |
| 10 | Poll Drive and mail, no inbound webhooks | Server stays unexposed, restart resumes from stored tokens |
| 11 | Local sandboxed Tesseract OCR | No data to vendors, deterministic, CPU only |
| 12 | Statistics-based history checks (median, MAD, fuzzy match) | Explainable, no model training |
| 13 | Only approved work becomes history | Prevents drafts and errors from polluting references |
