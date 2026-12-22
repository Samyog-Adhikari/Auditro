# OPERATIONS: Running & Distributing Auditro (Desktop `.exe` + Supabase + Optional `n8n`)

Version 0.3 | Used by: `TRD.md`, `ARCHITECTURE.md`

## 1. Operational Model (No Docker, No Redis, No SQLite)

Auditro runs as two simple parts:
1. **Desktop App (`AuditroSetup-x.y.z.exe`):** Installed per staff laptop into `%LOCALAPPDATA%\Programs\Auditro`. Connects directly to **Supabase** via HTTPS (`anon` key + per-user JWT). Works offline for local `#bill` rule checking; syncs tasks, activity, tickets, and history when online.
2. **Optional Automation PC (`n8n`):** Free native `n8n` (`npm install -g n8n`) running on **one** always-on Windows/Linux PC for 24/7 IMAP/SMTP polling, Google Drive `Inbox/` watching, daily task auto-generation, and SLA reminders.

## 2. Targets

| Item | Target |
|---|---|
| Supabase & Task availability | 99.9% (managed Supabase SLA) |
| Recovery time (database restore) | ≤ 2 hours from Supabase / `pg_dump` backup |
| `.exe` cold startup time | ≤ 4 seconds |
| Local `#bill` Excel check | ≤ 2 seconds |
| Realtime task claim sync | ≤ 3 seconds across staff laptops |

## 3. Packaging & Distributing the `.exe`

1. Build on Windows with `uv`:
   ```powershell
   uv run pyinstaller auditro.spec --clean --noconfirm
   ```
2. Compile Inno Setup installer (`installer/auditro.iss`) to produce `AuditroSetup-x.y.z.exe`.
3. Publish to a private GitHub Release (or shared firm Drive folder).
4. `auditro.exe` checks the configured release metadata on startup and shows a non-blocking **"Update available: vX.Y.Z"** banner in the status bar.

## 4. Monitoring & Alerts

- **Local app logs:** Rotating JSON logs in `%LOCALAPPDATA%\Auditro\logs\auditro.log` (no PANs, amounts, or keys).
- **Supabase health:** Status bar indicator (`Online / Realtime Connected` vs `Offline / Reconnecting`).
- **Optional `n8n` heartbeat & alerts:**
  - `n8n` Error Workflow sends an email or Telegram alert to the Admin if mail poll, Drive poll, or daily task generation fails.
  - Scheduled `08:30 Asia/Kathmandu` check alerts Admin if today's Daily Tasks were not generated.

## 5. Backups & Recovery

- **Supabase:** Enable Supabase scheduled backups + run a weekly native `pg_dump` script on the Admin PC (`restic` or encrypted archive to a second drive / off-site storage) so the firm always holds an independent copy.
- **Quarterly restore drill:** Restore SQL dump to a fresh test Supabase project or local Postgres instance and verify row counts + `activity_log` trigger.
- **Source files:** Remain in Google Drive Shared Drive (`DRIVE_INTEGRATION.md`).

## 6. Security Operations

- **Never distribute secrets in `.exe`:** Verify `dist/Auditro/` contains only `SUPABASE_URL` and `SUPABASE_ANON_KEY`. Never bundle `.env`, `service_role`, DB passwords, or SA keys.
- **Windows Credential Manager (`keyring`):** Stores user session tokens and optional OpenRouter key per Windows user profile.
- **Offboarding a staff member:**
  1. Set `profiles.is_active = false` in Supabase (Admin screen) — RLS immediately blocks all reads/writes.
  2. Disable their Google Workspace account (removes Drive access).
  3. Reassign any active `Daily Tasks` they held back to `Open` or another staff member.
- **Weekly checks:** `uv run pip-audit`, `uv run bandit -r src/auditro`.

## 7. Runbooks (Written in `M9`)

1. Installing & updating `auditro.exe` on a new staff laptop.
2. Offboarding staff & reassigning active daily tasks.
3. Restoring Supabase from backup.
4. Rotating Google OAuth / `n8n` Service Account / Mailbox passwords.
5. `n8n` mail or Drive workflow failing on the automation PC.
6. Troubleshooting local Tesseract OCR (`eng` + `nep` `tessdata`).

## 8. M14 Drive Gate Worker and Workspace Operations

- M14-T3 worker code is implemented locally. Apply migrations `0010_drive_gate_intake_requests.sql`, `0011_drive_gate_authorization.sql`, and `0012_drive_gate_worker.sql` to a dedicated Supabase test project before running the integration checks. Live behavior is pending owner validation.
- Run the headless Python Gate Worker as a separately managed process on the single always-on automation PC. Windows Task Scheduler/service supervision may restart it; n8n must not call Execute Command.
- Store the Supabase worker key in Windows Credential Manager under service `auditro_gate_worker` and account equal to `AUDITOR_WORKER_WORKER_ID` (default `auditro-gate-worker`). Keep the Google service-account JSON in a directory readable only by the dedicated worker Windows account. Neither credential may enter the staff `.exe`, desktop `.env`, git, or exported workflow JSON.
- Set `AUDITOR_WORKER_SUPABASE_URL` and `AUDITOR_WORKER_GOOGLE_SERVICE_ACCOUNT_FILE` in the worker process environment. `AUDITOR_WORKER_RULES_DIR` may point to the deployed rules directory; defaults to the repository rules directory. `AUDITOR_WORKER_SUPABASE_SECRET_KEY` is supported for dedicated test runs, while the persistent deployment key should come from Windows Credential Manager.
- Example setup from the project root (run under the same Windows account that will supervise the worker):

  ```powershell
  $env:AUDITOR_WORKER_SUPABASE_URL = "https://<project-ref>.supabase.co"
  $env:AUDITOR_WORKER_GOOGLE_SERVICE_ACCOUNT_FILE = "C:\ProgramData\Auditro\Secrets\drive-worker.json"
  $env:AUDITOR_WORKER_WORKER_ID = "auditro-gate-worker"
  python -c "import getpass, keyring; keyring.set_password('auditro_gate_worker', 'auditro-gate-worker', getpass.getpass('Supabase worker key: '))"
  python -m auditro.worker --once
  python -m auditro.worker
  ```

- The `--once` command processes at most one queued request and is suitable for a controlled smoke check. The no-argument command polls until stopped. Do not run against production while validating migrations or integration tests.
- The worker claims `intake_requests` using an atomic lease RPC, validates active staff/company-email and client/folder authorization, pins Drive revision metadata, verifies the download checksum, and calls the same Python ticket/rules services as the app. It writes safe result/reply codes and retries idempotently. A pass creates `ReadyForApproval`; a senior approval remains a separate action.
- The current bill checker accepts XLSX only. PDF/photo scans and app-side OCR verification require M13-T1; unsupported inputs receive a safe unsupported-file result until that work is complete.
- Owner-run integration setup requires `AUDITOR_TEST_SUPABASE_URL`, `AUDITOR_TEST_SUPABASE_ANON_KEY`, `AUDITOR_TEST_SUPABASE_SERVICE_ROLE_KEY`, `AUDITOR_TEST_ACCESS_TOKEN`, `AUDITOR_TEST_CLIENT_ID`, and `AUDITOR_TEST_CLIENT_CODE`. Use an isolated test project with an active staff profile authorized for the test client. Then run `python -m pytest -q tests/integration/test_intake_rpc.py`; report the actual output before marking live validation complete.
- Local checks: `python -m pytest -q tests/unit/test_gate_worker.py` and `python -m auditro.worker --help`. These do not validate Supabase SQL, Google credentials, or Windows Task Scheduler.
- n8n handles company-mail envelope validation, unique message IDs, Supabase intake insertion, and threaded response delivery. It never downloads through arbitrary URLs, runs a shell command, or decides pass/fail.
- Monitor worker heartbeat, oldest pending age, retry count, failure codes, and stale leases. Alert Admin when the queue stalls or a retry limit is reached. Do not put PANs, amounts, client names, file text, or private links in alerts.
- Back up new intake, compliance, document-request, batch, and time-tracking tables with Supabase and the existing encrypted `pg_dump` process. Confirm a restore preserves unique constraints, RLS, RPCs, and append-only activity triggers.
- Calendar schedules remain disabled until the firm provides and approves authoritative VAT/TDS/payroll due dates and holiday policy. Reminder drafts are not sent automatically without a configured and approved company-mail workflow.

The current `n8n/mail_intake.json`, `drive_intake.json`, and `threaded_reply.json` are templates, not a validated worker pipeline. Their credentials, sender-authentication checks, request idempotency, and thread headers must be completed and exercised in M14 before pilot use.
