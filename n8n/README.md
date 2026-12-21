# Native Single-PC `n8n` Workflows (Optional 24/7 Automation)

Install native `n8n` on **one** always-on Windows/Linux PC (no Docker required):

```powershell
npm install -g n8n
n8n start
```

Import the 5 JSON files in this folder via **n8n UI -> Workflows -> Import from File**:

1. `mail_intake.json` — Polls `gate@firm.com` IMAP every 2 minutes, filters `#bill` / invoice attachments, and registers submissions in Supabase.
2. `drive_intake.json` — Watches client `Inbox/` Google Drive folders and queues new files for processing.
3. `daily_task_generator.json` — Runs daily at `08:00` (`Asia/Kathmandu`) and calls Supabase RPC `generate_daily_tasks` (idempotent).
4. `sla_reminders.json` — Runs every 2 hours during office hours to alert overdue `WaitingReview` / `Open` tasks.
5. `threaded_reply.json` — Sends threaded `O1` email replies via SMTP when a ticket transitions to `Failed`, `Returned`, or `Released`.

## Required Credentials in Single-PC `n8n` (Never in Staff `.exe`)
- `Auditro Supabase Service` (HTTP Header Auth with `SUPABASE_URL` + `SUPABASE_SERVICE_ROLE_KEY`)
- `Firm Gate IMAP/SMTP` (`gate@firm.com` app password)
- `Google Drive OAuth2` (only on the automation PC)
