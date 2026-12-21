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
