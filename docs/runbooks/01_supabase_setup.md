# Runbook 01 — Supabase Provisioning & Migrations

1. Create a free/pro Supabase project at https://supabase.com.
2. Open **SQL Editor** and run in order:
   - `supabase/migrations/0001_core_schema.sql`
   - `supabase/migrations/0002_rls_and_rpcs.sql`
3. Enable **Authentication -> Providers -> Email** (and optionally Google OAuth).
4. Copy **Project URL** (`SUPABASE_URL`) and **anon public key** (`SUPABASE_ANON_KEY`) into `.env`.
5. Never place `SUPABASE_SERVICE_ROLE_KEY` in `.env` or any staff `.exe`.
