# Runbook 05 — Backup & Restore Drill

1. On the Admin PC, set `$env:SUPABASE_DB_URL` and run `.\scripts\backup_supabase.ps1`.
2. Verify restore quarterly into a staging Supabase branch with `pg_restore`.
