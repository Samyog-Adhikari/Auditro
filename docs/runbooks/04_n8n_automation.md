# Runbook 04 — Optional Single-PC `n8n` Automation

1. On one always-on PC: `npm install -g n8n && n8n start`.
2. Import all 5 workflows from `n8n/*.json`.
3. Configure Supabase Service Role, Firm IMAP/SMTP, and Drive OAuth credentials **only** inside that `n8n` instance.
