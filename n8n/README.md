# Native Single-PC `n8n` Workflows

Install native `n8n` on one always-on Windows or Linux automation PC. Docker is not used.

```powershell
npm install -g n8n
n8n start
```

## Workflow files

- `mail_intake.json` watches an unread Gmail mailbox, fetches the full message, accepts the `#bill client:<CODE>` subject and exactly one Google Drive link, validates the configured company domain and trusted Google `Authentication-Results`, and creates/binds one idempotent `intake_requests` row. It does not download files or run gate rules.
- `threaded_reply.json` polls the Supabase reply outbox, leases one completed request, and uses Gmail's Thread Reply operation. It checks the original thread for a stable request marker before sending, so a retry after a send/database interruption can record the existing reply instead of sending another.
- `drive_intake.json` remains an earlier Drive sync starter; it is not part of the Drive Link Gate intake path.
- `daily_task_generator.json` and `sla_reminders.json` remain the existing scheduled workflow definitions.

The gate worker remains a separately supervised Python process (`python -m auditro.worker`). n8n never uses Execute Command, downloads client files, or decides pass/fail. The shared worker and ticket pipeline now accept XLSX, PDF, DOCX, and supported image scans for `#bill`; other gates and live workflow validation remain pending.

## Credentials and environment

Import the workflows while inactive, then assign credentials in the n8n editor:

- `Auditro Gate Mailbox`: Google OAuth credential for the company gate mailbox, with Gmail read and send/modify access.
- `Auditro Supabase Service`: n8n's Supabase API credential configured with the project URL and service key. Restrict this credential to the automation PC and n8n credential store. Never export credentials or put them in workflow JSON, the desktop `.exe`, or source control.

Set these variables in the n8n process environment before starting n8n:

```powershell
$env:AUDITOR_SUPABASE_URL = "https://<project-ref>.supabase.co"
$env:AUDITOR_COMPANY_EMAIL_DOMAIN = "firm.example"
n8n start
```

Use the actual firm domain. The workflow checks the first `Authentication-Results` header supplied by Gmail, requires a Google authserv-id, DMARC pass for the company domain, and a matching passing SPF or DKIM identity. It also requires the sender address to use that domain. Confirm these fields against real company mail before activation; the code cannot establish trust from a sender's `From` text alone.

Unauthenticated mail is marked read without a reply to avoid backscatter to spoofed addresses. Authenticated malformed requests receive a brief correction reply with a Gmail-ID marker; the workflow checks the original thread for that marker before retrying. Valid messages are deduplicated by the Gmail internal message ID and RFC `Message-ID`; the Python worker later authorizes the active profile/client and checks Drive access. Worker-generated no-access, wrong-client, unsupported-file, needs-verification, and result responses are delivered through the durable reply outbox.

Both M14 workflows are inactive by default and disable n8n successful/error execution-data saving because mail content and links are sensitive. Apply migrations `0010_drive_gate_intake_requests.sql` through `0013_drive_gate_mail_delivery.sql` before testing them. Keep the worker's service credential and Google service-account file protected on the same automation PC.

## Validation status

The exported JSON, embedded JavaScript syntax, and local structural tests can be checked without credentials. n8n has not been installed here, so credential selection, import, Gmail polling, actual threaded replies, and live Supabase RPC behavior still require a dedicated test project/mailbox. Use `documents/OPERATIONS.md` for the exact owner-run setup and validation steps. Do not activate these workflows in production until those checks pass.
