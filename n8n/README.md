# Native Single-PC `n8n` Workflows (Optional 24/7 Automation)

Install native `n8n` on **one** always-on Windows/Linux PC (no Docker required):

```powershell
npm install -g n8n
n8n start
```

The 5 JSON files in this folder are starter templates. They can be inspected/imported for workflow structure, but the mail and Drive gate paths are not production-ready until M14-T1 through M14-T6 are implemented and validated:

1. `mail_intake.json` — Starter IMAP flow for gate requests; authenticated sender checks and idempotent intake remain planned.
2. `drive_intake.json` — Starter flow for client `Inbox/` Google Drive events; worker processing remains planned.
3. `daily_task_generator.json` — Runs daily at `08:00` (`Asia/Kathmandu`) and calls Supabase RPC `generate_daily_tasks` (idempotent).
4. `sla_reminders.json` — Runs every 2 hours during office hours to alert overdue `WaitingReview` / `Open` tasks.
5. `threaded_reply.json` — Sends threaded `O1` email replies via SMTP when a ticket transitions to `Failed`, `Returned`, or `Released`.

## Required Credentials in Single-PC `n8n` (Never in Staff `.exe`)
- `Auditro Supabase Service` (HTTP Header Auth with `SUPABASE_URL` + `SUPABASE_SERVICE_ROLE_KEY`)
- `Firm Gate IMAP/SMTP` (`gate@firm.com` app password)
- `Google Drive OAuth2` (only on the automation PC)

## Planned M14 Drive Link Gate

The current workflow JSONs are starter templates; mail/Drive parsing, authenticated sender checks, idempotent intake requests, and threaded reply headers are not yet implemented or validated. M14 proposes this separation:

1. The mail workflow validates the company-mail authentication envelope, parses `#<gate> client:<CODE>` and one Drive link, and inserts one `intake_requests` row keyed by message ID. It does not download files or run rules.
2. A separate headless Python Gate Worker runs on this same always-on PC under Task Scheduler/service supervision. It claims requests from Supabase, checks active profile/client/Drive-folder access, downloads a pinned file revision, and invokes the shared `TicketService` and deterministic Python rules.
3. The worker stores a ticket/round and safe reply text. The n8n threaded-reply workflow sends that response back in the original email thread.

Never use an Execute Command node for the worker. The worker and n8n may use automation-PC secrets only; none belong in workflow JSON or the staff `.exe`. The owner approved M14 Phase 1. The tasks and exact acceptance criteria are in `documents/TASK.md` M14-T1 through M14-T6; the mail and worker workflows remain unimplemented until their task IDs are completed and validated.
