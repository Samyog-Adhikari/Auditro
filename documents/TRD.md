# TRD: Quality Review Gate

Version 0.2 | Implements `PRD.md` using the structure in `ARCHITECTURE.md`

## 1. Technology stack

| Layer | Choice | Why this one |
|-------|--------|--------------|
| Language | Python 3.12 | Strong libraries for Excel, PDF, decimals, email |
| Web framework | Flask 3.x, application factory, blueprints | Requested; simple, stable, well understood |
| WSGI server | Gunicorn (sync workers, 2 to 4) | Standard production pairing for Flask |
| Validation and schemas | Pydantic v2 | One validation model for API payloads, rule files, submissions and settings |
| API docs | Spectree (OpenAPI from Pydantic) | Keeps Flask plus Pydantic, auto docs at `/apidocs` |
| ORM and migrations | SQLAlchemy 2.0 (typed) and Alembic | Mature, explicit, migration history |
| Database | PostgreSQL 16 | Transactions, constraints, JSONB, reliable backups |
| Queue and scheduler | Celery 5 with Redis 7, Celery beat | Retries, scheduling, visibility |
| Mail in | `imap-tools` | Clean IMAP API with UID and folder handling |
| Mail out | Python `smtplib` and `email.message.EmailMessage` | No extra dependency, full header control for threading |
| Excel parsing | `openpyxl` (read-only, `data_only=False` and `True` as needed) | Direct cell access, no pandas needed for parsing |
| CSV and tables | `pandas` only where aggregation is needed (reports) | Avoid heavy use in the hot path |
| PDF text and tables | `pdfplumber` | Native text and table extraction |
| PDF rasterising | `pypdfium2` | Permissive licence, fast page images |
| OCR engine | Tesseract 5 (`tessdata_best` eng and nep) via `pytesseract` | Local, offline, mature, supports Devanagari |
| OCR for PDFs | `ocrmypdf` | Searchable PDF/A output and text sidecar |
| Image processing | `opencv-python-headless`, Pillow, `pillow-heif`, NumPy | Deskew, denoise, threshold, perspective, HEIC |
| Office conversion | LibreOffice headless (sandbox only) | Legacy `.doc`, `.xls`, `.odt` to modern formats |
| Word files | `python-docx` | Text and tables from `.docx` |
| Fuzzy matching | `rapidfuzz` | Counterparty names, duplicates |
| Statistics | Python `statistics` and NumPy | Median, MAD, robust z-score (no ML) |
| Google Drive | `google-api-python-client`, `google-auth` | Drive v3 (changes, files, revisions) |
| Antivirus | ClamAV (`clamd` client) | Mandatory scan of every file |
| Output documents | `reportlab`, `pypdf`, `openpyxl` | Findings report, annotated PDF, data workbook, certificate |
| Money | `decimal.Decimal` | Never use float for money |
| Nepali dates | `nepali-datetime` | BS and AD conversion |
| Rule files | `PyYAML` (`safe_load`) validated by Pydantic | No code execution from rule files |
| Auth | `Authlib` (Google OIDC, restricted to firm domain), Flask-Login, Flask-WTF (CSRF); local break-glass admin with `argon2-cffi` and `pyotp` | Google handles identity and 2FA; Gate stores roles |
| Rate limiting | Flask-Limiter (Redis backend) | Protect login and API |
| Frontend | Jinja2 templates, HTMX, small CSS framework (Pico CSS or Tailwind CLI) | No SPA build chain |
| Logging | `structlog` (JSON) | Correlation IDs, structured fields |
| Metrics (optional) | `prometheus-client` | Queue and processing metrics |
| Testing | `pytest`, `pytest-cov`, `hypothesis`, `factory-boy`, Postgres via docker | Unit, property and integration tests |
| Quality tools | `ruff` (lint and format), `mypy --strict` on core modules, `pre-commit`, `bandit`, `pip-audit` | Consistent quality and supply-chain checks |
| Packaging | `uv` with lock file | Fast, reproducible installs |
| Containers | Docker and Docker Compose | Simple single-host deployment |
| Proxy | Caddy | Automatic TLS, small config |
| Backups | `pg_dump` and `restic` | Encrypted, deduplicated |
| CI | GitHub Actions or self-hosted Gitea Actions | Lint, type check, tests, image build |

Python dependencies are pinned in `uv.lock`. New dependencies need a note in the pull request.

## 2. Repository layout

```
gate/
  pyproject.toml
  uv.lock
  docker-compose.yml
  Dockerfile
  .env.example
  alembic.ini
  migrations/
  src/gate/
    __init__.py          # create_app()
    config.py            # Pydantic Settings
    extensions.py        # db, login, limiter, celery
    api/                 # blueprints, schemas, spectree
    dashboard/           # views, templates, static
    auth/                # models, views, 2FA, decorators
    clients/             # models, services
    tickets/             # models, state_machine.py, services
    approvals/           # matrix loader, services
    mailio/              # imap_client.py, smtp_client.py, threading.py, parsing.py
    ingest/              # router.py, intake, classify.py
    drive/               # client.py, poller.py, access.py, pin.py, writer.py
    safety/              # clamav.py, filetype.py, limits.py
    ocr/                 # preprocess.py, engine.py (OcrEngine protocol), layout.py, tables.py
    extract/             # profiles/, anchors.py, patterns.py, confidence.py, parsers/<gate>.py
    history/             # store.py, backfill.py, context.py, stats.py
    outputs/             # findings_report.py, data_workbook.py, annotate.py, certificate.py
    rules/               # loader.py, models.py, engine.py, checks/, params/
    notify/              # composers, templates (txt and html)
    audit/               # append-only logger
    reports/             # queries, csv
    tasks/               # celery tasks
    utils/               # money.py, dates_bs.py, words_np.py, hashing.py
  rules/                 # YAML rule sets (version-controlled content)
    bill/ vat/ tds/ ...
    approval_matrix.yaml
  templates_xlsx/        # official Excel templates per gate
  tests/
    unit/ integration/ golden/<gate>/ fixtures/
  docs/                  # these md files
```

## 3. Configuration

All config via environment variables, parsed once into a Pydantic `Settings` object. App refuses to start on invalid settings.

| Variable | Purpose |
|----------|---------|
| `GATE_ENV` | `dev`, `test`, `prod` |
| `SECRET_KEY` | Flask session signing |
| `DATABASE_URL` | Postgres DSN |
| `REDIS_URL` | Redis DSN |
| `IMAP_HOST`, `IMAP_USER`, `IMAP_PASSWORD`, `IMAP_FOLDER` | Inbound mailbox |
| `SMTP_HOST`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` | Outbound |
| `MAIL_POLL_SECONDS` | Default 30 |
| `ALLOWED_SENDER_DOMAIN` | Optional domain allow-list |
| `ATTACHMENT_MAX_MB` | Default 15 |
| `FILE_STORE_PATH` | Attachment volume path |
| `RULES_DIR` | Path to rule YAML |
| `TZ` | `Asia/Kathmandu` |
| `GOOGLE_SA_KEY_FILE` | Service account key (Docker secret path) |
| `GOOGLE_WORKSPACE_DOMAIN` | Allowed sign-in domain and DWD subject domain |
| `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET` | Dashboard sign-in |
| `DRIVE_SHARED_DRIVE_ID` | The firm's Shared Drive |
| `DRIVE_POLL_SECONDS` | Default 30 |
| `OCR_LANGS` | Default `eng+nep` |
| `OCR_MAX_PAGES`, `OCR_PAGE_TIMEOUT_S` | Defaults 50 and 120 |
| `OCR_CONF_ACCEPT`, `OCR_CONF_VERIFY` | Defaults 0.90 and 0.70 |
| `WORKING_COPY_TTL_DAYS` | Default 7 |
| `CLAMD_HOST` | ClamAV service |
| `HEARTBEAT_URL` | External dead-man switch URL |

## 4. Data model (PostgreSQL)

All tables have `id` (UUID or bigserial), `created_at`, `updated_at` (UTC). Money columns are `NUMERIC(18,2)`. Foreign keys and check constraints enforced in the database.

### users
`id, email (unique, citext), full_name, role (enum: junior, senior, manager, partner, admin), can_approve_rules (bool), password_hash, totp_secret_enc, is_active, last_login_at`

### clients
`id, code (unique), legal_name, pan, vat_registered (bool), vat_no, pan_required_on_invoice (bool), invoice_series (text), payment_terms_days, risk_level (low, medium, high), default_senior_id, default_partner_id, is_active, notes`

### client_services
`id, client_id, service_name, default_rate (numeric), unit, vat_applicable (bool), tds_applicable (bool), tds_category, is_active` (the agreed service catalogue the gate checks lines against)

### mail_messages
`id, direction (in/out), mailbox, imap_uidvalidity, imap_uid, message_id (unique per direction), in_reply_to, references (text[]), from_addr, to_addrs, subject, received_at, sent_at, ticket_id (nullable), status (received, processed, rejected, error), raw_path`

### tickets
`id, ticket_no (unique, e.g. QG-2083-0142), gate (enum), client_id, submitter_id, status (enum, see state machine), current_round, rule_set_version, opened_at, closed_at, assigned_senior_id`

### rounds
`id, ticket_id, round_no, submitted_by, mail_message_id, submission_hash, rule_set_version, result (passed, failed), blockers, majors, minors, infos, checked_at` (unique `ticket_id, round_no`)

### submissions
`id, round_id, gate, data (JSONB: normalised parsed content), source_file_id`

### attachments
`id, round_id, filename, mime, size_bytes, sha256, storage_path`

### findings
`id, round_id, rule_id, severity (blocker, major, minor, info), message, fix_hint, location (JSONB: sheet, cell or row), wiki_ref, status_vs_previous (new, still_open, resolved), details (JSONB)`

### approvals
`id, ticket_id, step_no, required_role, approver_id, decision (approved, returned), comment, decided_at`

### rule_sets
`id, gate, version, status (draft, approved, retired), git_commit, content_hash, approved_by, approved_at, effective_from_bs, effective_from_ad`

### Additions in v0.2

- `users`: add `google_email` (unique), `google_sub`.
- `clients`: add `drive_folder_id`, `drive_inbox_ids (JSONB per gate)`, `drive_output_id`, `drive_approved_id`, `drive_archive_id`.
- `tickets`: add statuses `Unrouted`, `Ingesting`, `Extracting`, `NeedsVerification`, `Unreadable`, `Error`; add `origin` (mail, drive).
- `documents`: `id, round_id, drive_file_id, drive_revision_id, drive_md5, sha256, filename, mime, size_bytes, pages, capture_type (native_pdf, scan, photo, excel, docx), working_path, purged_at, source_changed (bool)`.
- `ocr_pages`: `id, document_id, page_no, pass_no, engine, langs, mean_conf, text, words (JSONB: text, bbox, conf), rotation, deskew_deg`.
- `extracted_fields`: `id, round_id, field, value_raw, value_ocr, value_final, page_no, bbox, method, ocr_conf, confidence, status (accepted, unverified, verified, corrected), verified_by, verified_at`.
- `drive_sync_state`: `id, drive_id, page_token, last_success_at`.
- `drive_access_log`: `id, at, actor_id, file_id, action, result, impersonated (bool), ticket_id`.
- `history_facts`, `counterparties`, `exceptions`: as in `HISTORY_REFERENCE.md` Section 3.
- `outputs`: `id, round_id, type (O1..O7), drive_file_id, name, sha256, created_at`.
- `layout_profiles`: `id, client_id (nullable), name, gate, match (JSONB), fields (JSONB), version, created_by, approved_by`.

### audit_log (append-only)
`id, at, actor_id (nullable for system), action, entity_type, entity_id, before (JSONB), after (JSONB), ip, correlation_id`
Database role used by the app has `INSERT` and `SELECT` only on this table.

### Indexes
`tickets(client_id, gate, status)`, `findings(round_id, severity)`, `mail_messages(message_id)`, `rounds(ticket_id, round_no)`, `audit_log(entity_type, entity_id, at)`.

## 5. Mail processing pipeline

Celery task `poll_mailbox` runs every `MAIL_POLL_SECONDS`, guarded by a Redis lock so only one poll runs at a time.

1. Connect to IMAP, select `INBOX`, fetch unseen messages (headers first).
2. For each message, insert into `mail_messages` with `status=received`. A unique constraint on `message_id` makes this idempotent. If it already exists, skip.
3. Enqueue `process_mail(mail_id)` and move the message to a working state (mark seen only after the DB write).
4. `process_mail`:
   1. Reject if sender not allowed, `Auto-Submitted` header present, or sender equals gate address.
   2. Parse subject and first lines: gate tag (`#bill`), `client:<CODE>`, ticket ID.
   3. Resolve ticket: ID in subject, else `In-Reply-To` or `References`. If none and this is a new submission, create ticket.
   4. Validate attachments: type in allow-list (`OCR_PIPELINE.md` Section 2), size and page limits, no macros, MIME and magic bytes agree, ClamAV clean, SHA-256 stored.
   5. Hand the files to the ingestion pipeline: access check, fetch and pin, safety checks, native read or OCR, classification, extraction, confidence, verification if needed (`OCR_PIPELINE.md`). Drive submissions enter the same pipeline from the Drive poller (`DRIVE_INTEGRATION.md` Section 7).
   6. Load `ClientContext` from the database.
   7. Run the rule engine. Persist round, submission and findings in one transaction.
   8. Update ticket status through the state machine.
   9. Compose and send the threaded reply. Store the outbound message record.
   10. Move the original mail to `Processed` (or `Rejected` or `Error`).
5. On exception: log with correlation ID, retry up to 3 times with exponential backoff, then set `Error`, move mail to `Error` folder, and email the admin.

Outbound reply headers:
```
From: Quality Gate <gate@firm.com.np>
To: <junior>
Subject: Re: <original subject> [QG-2083-0142]
In-Reply-To: <original Message-ID>
References: <thread chain>
Auto-Submitted: auto-replied
X-Gate-Ticket: QG-2083-0142
X-Gate-Round: 2
```

## 6. Ticket numbering

`QG-<BS year>-<4 digit sequence>`, sequence from a Postgres sequence per BS year, created on first use of the year. Example `QG-2083-0142`.

## 7. Parsing and the submission model

Parser per gate lives in `ingest/parsers/`. Each returns a typed Pydantic model.

Example `BillSubmission`:

```python
class BillLine(BaseModel):
    row: int
    description: str
    quantity: Decimal
    rate: Decimal
    amount: Decimal
    vat_applicable: bool

class BillHeader(BaseModel):
    invoice_no: str
    invoice_date_bs: str          # "2083-08-05"
    seller_pan: str
    buyer_name: str
    buyer_pan: str | None
    title: str                    # "Tax Invoice" etc.
    discount: Decimal
    taxable_total: Decimal
    vat_amount: Decimal
    grand_total: Decimal
    amount_in_words: str
    payment_terms_days: int | None

class BillSubmission(BaseModel):
    header: BillHeader
    lines: list[BillLine]
    pdf_text: str | None
```

Parser rules:
- Excel template has a hidden version cell. Mismatch gives a "download latest template" reply.
- Read cells by named ranges, not by position, so layout tweaks do not break parsing.
- Parse failures produce findings with rule ID `PARSE-xxx` and cell references; they are Blockers.
- Formulas in the sheet: the parser reads the cached values and also flags any cell with an error value (`#REF!`, `#DIV/0!`).

Extraction metadata: every value in a submission built from OCR or PDF carries `FieldMeta(source, page, bbox, raw, ocr_conf, confidence, status)`. Excel template values carry `source="template"`, `confidence=1.0`. Rules read values and, where required, confidence (`RULES.md` Section 4.1).

## 8. Rule engine interface

```python
class Finding(BaseModel):
    rule_id: str
    severity: Literal["blocker", "major", "minor", "info"]
    message: str
    fix_hint: str | None
    location: dict | None
    wiki_ref: str | None

class RuleEngine:
    def run(self, gate: str, submission: BaseModel, client: ClientContext,
            history: HistoryContext, on_date_bs: str) -> RunResult: ...
```

`HistoryContext` provides read-only facts loaded in one batch before the run: invoice register and last number per series, rate history per item, monthly totals, counterparties, valid waivers, previous round findings and the submitter's recent failure counts. The engine itself performs no I/O. Details of rule files and checks are in `RULES.md`.

Gate passes when there are zero findings of severity `blocker` or `major`.

## 9. REST API (internal, versioned)

Base path `/api/v1`. JSON. Session cookie auth with CSRF for browser use. Optional per-user API tokens for scripts.

| Method and path | Purpose | Roles |
|-----------------|---------|-------|
| `GET /tickets` | List with filters (status, gate, client, submitter, date) | all (juniors see own) |
| `GET /tickets/{id}` | Ticket with rounds, findings, approvals | all with access |
| `GET /tickets/{id}/rounds/{n}` | One round with findings | all with access |
| `POST /tickets/{id}/approve` | Approve current step | senior and above, not submitter |
| `POST /tickets/{id}/return` | Return with comment | senior and above |
| `POST /tickets/{id}/release` | Mark released to client | junior, senior |
| `POST /tickets/{id}/cancel` | Cancel | submitter, senior |
| `GET /clients`, `POST /clients`, `PATCH /clients/{id}` | Client master | senior and above |
| `GET /rules/{gate}` | Active rule set and versions | senior and above |
| `POST /rules/{gate}/dry-run` | Upload sample file, get findings, no ticket created | senior and above |
| `POST /rules/{gate}/versions/{v}/approve` | Activate a version | users with `can_approve_rules` |
| `GET /reports/first-pass` etc. | Report data and CSV | manager and above |
| `GET /tickets/{id}/documents` | Files, pinned revisions, capture type, OCR status | with access |
| `GET /tickets/{id}/verification` | Fields needing verification with page images and boxes | submitter, senior and above |
| `PUT /tickets/{id}/verification` | Confirm or correct values (audited) | submitter, senior and above |
| `POST /tickets/{id}/route` | Pick gate for an Unrouted ticket | submitter, senior |
| `POST /findings/{id}/waive` | Accept exception with reason and expiry | senior and above |
| `GET /history/{client}/{key}` | Reference records for a finding | with Drive access |
| `GET /profiles`, `POST /profiles` | Layout profiles | senior and above |
| `GET /system/status` | Poller, OCR and Drive health for the banner | all |
| `GET /health`, `GET /ready` | Liveness and readiness | public (internal) |

Error format:
```json
{ "error": { "code": "TICKET_STATE_INVALID", "message": "Ticket is already approved.", "correlation_id": "..." } }
```

## 10. Security requirements

- Passwords hashed with Argon2id. Mandatory TOTP 2FA for all dashboard users.
- Session cookies: `HttpOnly`, `Secure`, `SameSite=Lax`. CSRF protection on all state-changing browser requests.
- Rate limits on login and API.
- Role checks in a single decorator layer. Juniors can only see their own tickets.
- Attachments: stored outside web root, never executed, size and type limits, `.xlsm` and macros rejected, open workbooks in read-only mode, no external link following. Optional ClamAV scan container.
- YAML via `safe_load` only. Rule files cannot execute code.
- Every uploaded or fetched file is scanned by ClamAV before parsing. Macros, encrypted archives and executable content are rejected.
- File parsing, OCR and LibreOffice conversion run only in the sandboxed `ocr-worker`: non-root, read-only root filesystem, no network, CPU, memory, time and file-size limits, decompression bomb guards (pixel and expanded-size limits).
- Drive access is checked at intake, fetch, view and write (`DRIVE_INTEGRATION.md` AC-1 to AC-12). The service account has minimal roles. Domain-wide delegation scopes are minimal and every impersonated call is logged.
- Working copies live on an encrypted volume and are purged after `WORKING_COPY_TTL_DAYS`.
- The Gate never creates Drive share links.
- Secrets never in git. `.env` excluded. Production secrets also stored in Vaultwarden.
- Logs contain IDs, never amounts, PANs or file contents.
- Dependency audit (`pip-audit`) and static scan (`bandit`) in CI.
- Database app role cannot update or delete from `audit_log`.
- All traffic over TLS. Service reachable only through LAN or VPN.

## 11. Performance and capacity targets

| Item | Target |
|------|--------|
| Intake to first reply, up to 10 pages (P95) | 5 minutes or less including poll interval |
| OCR per page per core | Measured in spike (planning figure 3 to 6 seconds) |
| History context load | Under 300 ms |
| Drive change detection | 30 seconds or less |
| Rule run for one bill | Under 1 second |
| Dashboard page load | Under 1 second |
| Volume sizing | 20 users, up to 500 submissions a day without change |

Server minimum: 4 cores, 8 GB RAM, SSD 256 GB or more, plus a second disk for backups.

## 12. Reliability and recovery

- RPO: 24 hours (nightly backup). Optional hourly WAL archiving later.
- RTO: 4 hours using documented restore steps.
- Mail is never deleted by the Gate. Failed items remain in the `Error` folder.
- Quarterly restore drill, results recorded.
- 24/7 operation, monitoring, alerting, power and network resilience are specified in `OPERATIONS.md`.
- Pull-based intake with stored tokens means outages delay but do not lose submissions.

## 13. Testing strategy

| Level | What | Tooling |
|-------|------|---------|
| Unit | Money math, BS dates, amount-in-words, each check function | pytest, hypothesis |
| Rule golden tests | For each rule, fixtures that must pass and fixtures that must fail with exact expected findings | pytest, files in `tests/golden/<gate>/` |
| Integration | Parser to engine to ticket to reply using a fake IMAP and SMTP server | pytest, GreenMail or a local test server |
| API | Role checks, state transitions, error shapes | pytest, Flask test client |
| Security | Auth bypass, CSRF, upload abuse | pytest plus manual checklist |
| End to end | Real mailbox in a staging account, full lifecycle | scripted run before each release |
| OCR and extraction accuracy | Labelled corpus of 200+ documents, field-level accuracy per capture type, run in CI | pytest, corpus runner |
| Drive access | Users with and without folder access at every checkpoint | pytest with a test Shared Drive |
| History | Synthetic series for each HIST check | pytest, hypothesis |
| Failure drills | Kill worker, cut network, expire token, fill disk | Scripted drills before pilot |

Coverage gates: 90 percent on `rules/`, `tickets/state_machine.py`, `utils/`; 80 percent overall. A new rule cannot be merged without both a passing and a failing fixture.

## 14. Observability

- Structured logs with `correlation_id` per mail and request.
- Metrics: mails received, processed, rejected, errors; rule run time; queue depth; tickets by state.
- Daily admin digest email: counts, errors, oldest open ticket.
- Alert email if: no poll success for 10 minutes, queue depth above threshold, disk above 80 percent, backup failed.

## 15. Deployment

- `docker compose up -d` brings up proxy, web, worker, ocr-worker, clamav, beat, postgres, redis, backup.
- Migrations run by a one-shot `migrate` service before web starts.
- Release flow: merge to main, CI builds image, tag, pull on server, run migrations, restart. Rollback by previous image tag and database backup.
- Environments: `dev` (laptop), `staging` (same compose, test mailbox), `prod`.

## 16. Out of scope in this TRD

Generative AI features, handwriting recognition, cross-client benchmarking, direct IRD integration, client portal, mobile app.
