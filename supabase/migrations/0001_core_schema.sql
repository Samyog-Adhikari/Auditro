-- Auditro v0.3 Core Schema for Supabase (PostgreSQL 16+)
-- Run in Supabase SQL Editor: 0001_core_schema.sql, then 0002_rls_and_rpcs.sql

CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- 1. Profiles (1:1 with auth.users)
CREATE TABLE IF NOT EXISTS public.profiles (
    id UUID PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
    email TEXT NOT NULL UNIQUE CHECK (email = lower(email)),
    full_name TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'junior'
        CHECK (role IN ('junior', 'senior', 'manager', 'partner', 'admin')),
    can_approve_rules BOOLEAN NOT NULL DEFAULT FALSE,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    google_email TEXT UNIQUE,
    last_seen_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 2. Clients & Access Membership
CREATE TABLE IF NOT EXISTS public.clients (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    code TEXT NOT NULL UNIQUE,
    legal_name TEXT NOT NULL,
    pan TEXT NOT NULL,
    vat_registered BOOLEAN NOT NULL DEFAULT FALSE,
    vat_no TEXT,
    pan_required_on_invoice BOOLEAN NOT NULL DEFAULT TRUE,
    invoice_series TEXT NOT NULL DEFAULT '',
    payment_terms_days INTEGER NOT NULL DEFAULT 30 CHECK (payment_terms_days >= 0),
    risk_level TEXT NOT NULL DEFAULT 'low' CHECK (risk_level IN ('low', 'medium', 'high')),
    default_senior_id UUID REFERENCES public.profiles(id),
    default_partner_id UUID REFERENCES public.profiles(id),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    notes TEXT,
    drive_folder_id TEXT,
    drive_inbox_ids JSONB NOT NULL DEFAULT '{}'::jsonb,
    drive_output_id TEXT,
    drive_approved_id TEXT,
    drive_archive_id TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS public.client_members (
    client_id UUID NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    can_view_files BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (client_id, user_id)
);

CREATE TABLE IF NOT EXISTS public.client_services (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    client_id UUID NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
    service_name TEXT NOT NULL,
    default_rate NUMERIC(18,2) NOT NULL CHECK (default_rate >= 0),
    unit TEXT NOT NULL DEFAULT 'unit',
    vat_applicable BOOLEAN NOT NULL DEFAULT TRUE,
    tds_applicable BOOLEAN NOT NULL DEFAULT FALSE,
    tds_category TEXT,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_client_services_client ON public.client_services(client_id);

-- 3. Master & Daily Task Lists
CREATE SEQUENCE IF NOT EXISTS public.master_task_code_seq START 1;
CREATE SEQUENCE IF NOT EXISTS public.daily_task_code_seq START 1;

CREATE TABLE IF NOT EXISTS public.master_tasks (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    code TEXT NOT NULL UNIQUE DEFAULT ('MT-' || lpad(nextval('public.master_task_code_seq')::text, 4, '0')),
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    client_id UUID REFERENCES public.clients(id),
    gate TEXT NOT NULL DEFAULT 'general'
        CHECK (gate IN ('bill', 'vat', 'tds', 'ledger', 'bank', 'payroll', 'itr', 'mail', 'general')),
    priority TEXT NOT NULL DEFAULT 'medium'
        CHECK (priority IN ('low', 'medium', 'high', 'urgent')),
    recurrence TEXT NOT NULL DEFAULT 'none'
        CHECK (recurrence IN ('none', 'daily', 'weekly', 'monthly', 'quarterly', 'annual')),
    due_rule JSONB NOT NULL DEFAULT '{}'::jsonb,
    est_minutes INTEGER NOT NULL DEFAULT 30 CHECK (est_minutes > 0),
    default_assignee_id UUID REFERENCES public.profiles(id),
    checklist JSONB NOT NULL DEFAULT '[]'::jsonb,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_by UUID REFERENCES public.profiles(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS public.daily_tasks (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    task_code TEXT NOT NULL UNIQUE,
    master_task_id UUID REFERENCES public.master_tasks(id) ON DELETE SET NULL,
    task_date_ad DATE NOT NULL,
    task_date_bs TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    client_id UUID REFERENCES public.clients(id),
    gate TEXT NOT NULL DEFAULT 'general'
        CHECK (gate IN ('bill', 'vat', 'tds', 'ledger', 'bank', 'payroll', 'itr', 'mail', 'general')),
    priority TEXT NOT NULL DEFAULT 'medium'
        CHECK (priority IN ('low', 'medium', 'high', 'urgent')),
    status TEXT NOT NULL DEFAULT 'Open'
        CHECK (status IN ('Open', 'Assigned', 'Claimed', 'InProgress', 'WaitingReview', 'Done', 'Cancelled')),
    assigned_to UUID REFERENCES public.profiles(id),
    assigned_by UUID REFERENCES public.profiles(id),
    assignment_source TEXT NOT NULL DEFAULT 'none'
        CHECK (assignment_source IN ('none', 'admin', 'self_pick')),
    assigned_at TIMESTAMPTZ,
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    due_at TIMESTAMPTZ,
    ticket_id UUID,
    notes TEXT,
    created_by UUID REFERENCES public.profiles(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_daily_tasks_master_date
    ON public.daily_tasks(master_task_id, task_date_ad)
    WHERE master_task_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_daily_tasks_date_status ON public.daily_tasks(task_date_ad, status);
CREATE INDEX IF NOT EXISTS ix_daily_tasks_assigned_to ON public.daily_tasks(assigned_to, task_date_ad);

CREATE TABLE IF NOT EXISTS public.task_comments (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    daily_task_id UUID NOT NULL REFERENCES public.daily_tasks(id) ON DELETE CASCADE,
    author_id UUID NOT NULL REFERENCES public.profiles(id),
    body TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 4. Quality Review Gate
CREATE TABLE IF NOT EXISTS public.ticket_sequences (
    bs_year INTEGER PRIMARY KEY,
    last_number INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS public.tickets (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    ticket_no TEXT NOT NULL UNIQUE,
    gate TEXT NOT NULL CHECK (gate IN ('bill', 'vat', 'tds', 'ledger', 'bank', 'payroll', 'itr', 'mail')),
    origin TEXT NOT NULL DEFAULT 'desktop' CHECK (origin IN ('desktop', 'mail', 'drive')),
    client_id UUID NOT NULL REFERENCES public.clients(id),
    submitter_id UUID NOT NULL REFERENCES public.profiles(id),
    daily_task_id UUID REFERENCES public.daily_tasks(id) ON DELETE SET NULL,
    status TEXT NOT NULL DEFAULT 'Submitted'
        CHECK (status IN (
            'Submitted', 'Rejected', 'Unrouted', 'Ingesting', 'Unreadable',
            'Extracting', 'NeedsVerification', 'AutoChecking', 'Returned',
            'GatePassed', 'SeniorReview', 'ReturnedBySenior',
            'AwaitingFinalApproval', 'Approved', 'Released', 'Cancelled', 'Error'
        )),
    current_round INTEGER NOT NULL DEFAULT 1 CHECK (current_round >= 0),
    rule_set_version TEXT,
    opened_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    closed_at TIMESTAMPTZ,
    assigned_senior_id UUID REFERENCES public.profiles(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_tickets_client_gate_status ON public.tickets(client_id, gate, status);

ALTER TABLE public.daily_tasks
    DROP CONSTRAINT IF EXISTS fk_daily_tasks_ticket_id;
ALTER TABLE public.daily_tasks
    ADD CONSTRAINT fk_daily_tasks_ticket_id
    FOREIGN KEY (ticket_id) REFERENCES public.tickets(id) ON DELETE SET NULL;

CREATE TABLE IF NOT EXISTS public.mail_messages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    direction TEXT NOT NULL CHECK (direction IN ('in', 'out')),
    mailbox TEXT NOT NULL,
    imap_uidvalidity INTEGER,
    imap_uid INTEGER,
    message_id TEXT NOT NULL,
    in_reply_to TEXT,
    "references" TEXT[] NOT NULL DEFAULT '{}',
    from_addr TEXT NOT NULL,
    to_addrs TEXT NOT NULL,
    subject TEXT NOT NULL DEFAULT '',
    received_at TIMESTAMPTZ,
    sent_at TIMESTAMPTZ,
    ticket_id UUID REFERENCES public.tickets(id),
    status TEXT NOT NULL DEFAULT 'received'
        CHECK (status IN ('received', 'processed', 'rejected', 'error')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (direction, message_id)
);

CREATE TABLE IF NOT EXISTS public.rounds (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    ticket_id UUID NOT NULL REFERENCES public.tickets(id) ON DELETE CASCADE,
    round_no INTEGER NOT NULL,
    submitted_by UUID NOT NULL REFERENCES public.profiles(id),
    mail_message_id UUID REFERENCES public.mail_messages(id),
    submission_hash TEXT,
    rule_set_version TEXT,
    result TEXT NOT NULL DEFAULT 'pending' CHECK (result IN ('pending', 'passed', 'failed')),
    blockers INTEGER NOT NULL DEFAULT 0,
    majors INTEGER NOT NULL DEFAULT 0,
    minors INTEGER NOT NULL DEFAULT 0,
    infos INTEGER NOT NULL DEFAULT 0,
    checked_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (ticket_id, round_no)
);

CREATE TABLE IF NOT EXISTS public.submissions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    round_id UUID NOT NULL UNIQUE REFERENCES public.rounds(id) ON DELETE CASCADE,
    gate TEXT NOT NULL,
    data JSONB NOT NULL,
    source_file_id UUID,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS public.documents (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    round_id UUID NOT NULL REFERENCES public.rounds(id) ON DELETE CASCADE,
    drive_file_id TEXT,
    drive_revision_id TEXT,
    drive_md5 TEXT,
    sha256 TEXT NOT NULL,
    filename TEXT NOT NULL,
    mime TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    pages INTEGER NOT NULL DEFAULT 1,
    capture_type TEXT NOT NULL DEFAULT 'other'
        CHECK (capture_type IN ('native_pdf', 'scan', 'photo', 'excel', 'docx', 'other')),
    source_changed BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_documents_sha256 ON public.documents(sha256);

CREATE TABLE IF NOT EXISTS public.ocr_pages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id UUID NOT NULL REFERENCES public.documents(id) ON DELETE CASCADE,
    page_no INTEGER NOT NULL,
    pass_no INTEGER NOT NULL DEFAULT 1,
    engine TEXT NOT NULL DEFAULT 'tesseract5',
    langs TEXT NOT NULL DEFAULT 'eng+nep',
    mean_conf NUMERIC(5,4) NOT NULL DEFAULT 0,
    text TEXT NOT NULL DEFAULT '',
    words JSONB NOT NULL DEFAULT '[]'::jsonb,
    rotation INTEGER NOT NULL DEFAULT 0,
    deskew_deg NUMERIC(6,2) NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS public.extracted_fields (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    round_id UUID NOT NULL REFERENCES public.rounds(id) ON DELETE CASCADE,
    document_id UUID REFERENCES public.documents(id),
    field TEXT NOT NULL,
    value_raw TEXT,
    value_ocr TEXT,
    value_final TEXT,
    page_no INTEGER,
    bbox JSONB,
    method TEXT NOT NULL DEFAULT 'template',
    ocr_conf NUMERIC(5,4),
    confidence NUMERIC(5,4) NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'unverified'
        CHECK (status IN ('template', 'accepted', 'unverified', 'verified', 'corrected')),
    verified_by UUID REFERENCES public.profiles(id),
    verified_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS public.findings (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    round_id UUID NOT NULL REFERENCES public.rounds(id) ON DELETE CASCADE,
    rule_id TEXT NOT NULL,
    severity TEXT NOT NULL CHECK (severity IN ('blocker', 'major', 'minor', 'info')),
    message TEXT NOT NULL,
    fix_hint TEXT,
    location JSONB,
    wiki_ref TEXT,
    status_vs_previous TEXT NOT NULL DEFAULT 'new'
        CHECK (status_vs_previous IN ('new', 'still_open', 'resolved')),
    details JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_findings_round_severity ON public.findings(round_id, severity);

CREATE TABLE IF NOT EXISTS public.approvals (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    ticket_id UUID NOT NULL REFERENCES public.tickets(id) ON DELETE CASCADE,
    step_no INTEGER NOT NULL,
    required_role TEXT NOT NULL,
    approver_id UUID NOT NULL REFERENCES public.profiles(id),
    decision TEXT NOT NULL CHECK (decision IN ('approved', 'returned')),
    comment TEXT,
    decided_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS public.rule_sets (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    gate TEXT NOT NULL,
    version TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'approved', 'retired')),
    git_commit TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    approved_by UUID REFERENCES public.profiles(id),
    approved_at TIMESTAMPTZ,
    effective_from_bs TEXT,
    effective_from_ad DATE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (gate, version)
);

CREATE TABLE IF NOT EXISTS public.outputs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    round_id UUID NOT NULL REFERENCES public.rounds(id) ON DELETE CASCADE,
    type TEXT NOT NULL CHECK (type IN ('O1', 'O2', 'O3', 'O4', 'O5', 'O6', 'O7')),
    drive_file_id TEXT,
    name TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS public.layout_profiles (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    client_id UUID REFERENCES public.clients(id),
    name TEXT NOT NULL,
    gate TEXT NOT NULL,
    match JSONB NOT NULL,
    fields JSONB NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    created_by UUID NOT NULL REFERENCES public.profiles(id),
    approved_by UUID REFERENCES public.profiles(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 5. History & Waivers
CREATE TABLE IF NOT EXISTS public.counterparties (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    client_id UUID NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    normalized_name TEXT NOT NULL,
    pan TEXT,
    first_seen DATE NOT NULL,
    last_seen DATE NOT NULL,
    verified BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_counterparties_client_norm ON public.counterparties(client_id, normalized_name);

CREATE TABLE IF NOT EXISTS public.history_facts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    client_id UUID NOT NULL REFERENCES public.clients(id),
    gate TEXT NOT NULL,
    fact_type TEXT NOT NULL,
    key TEXT NOT NULL,
    period_bs TEXT NOT NULL,
    date_bs TEXT NOT NULL,
    date_ad DATE NOT NULL,
    amount NUMERIC(18,2),
    quantity NUMERIC(18,4),
    counterparty_id UUID REFERENCES public.counterparties(id),
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    source_ticket_id UUID REFERENCES public.tickets(id),
    source_drive_file_id TEXT,
    source_revision TEXT,
    trust TEXT NOT NULL DEFAULT 'high' CHECK (trust IN ('high', 'medium', 'legacy-unverified')),
    superseded_by UUID REFERENCES public.history_facts(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_history_client_gate_key ON public.history_facts(client_id, gate, fact_type, key);

CREATE TABLE IF NOT EXISTS public.exceptions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    client_id UUID NOT NULL REFERENCES public.clients(id),
    gate TEXT NOT NULL,
    rule_id TEXT NOT NULL,
    scope_key TEXT NOT NULL,
    reason TEXT NOT NULL,
    created_by UUID NOT NULL REFERENCES public.profiles(id),
    approved_by UUID NOT NULL REFERENCES public.profiles(id),
    expires_at TIMESTAMPTZ,
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'expired', 'revoked')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 6. Drive Sync & Access Logs
CREATE TABLE IF NOT EXISTS public.drive_sync_state (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    drive_id TEXT NOT NULL UNIQUE,
    page_token TEXT NOT NULL,
    last_success_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS public.drive_access_log (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    at TIMESTAMPTZ NOT NULL DEFAULT now(),
    actor_id UUID REFERENCES public.profiles(id),
    file_id TEXT NOT NULL,
    action TEXT NOT NULL,
    result TEXT NOT NULL,
    impersonated BOOLEAN NOT NULL DEFAULT FALSE,
    ticket_id UUID REFERENCES public.tickets(id)
);

-- 7. Immutable Admin Activity Log
CREATE TABLE IF NOT EXISTS public.activity_log (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    at TIMESTAMPTZ NOT NULL DEFAULT now(),
    actor_id UUID REFERENCES public.profiles(id),
    actor_name TEXT NOT NULL DEFAULT 'system',
    action TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    client_id UUID REFERENCES public.clients(id),
    summary TEXT NOT NULL DEFAULT '',
    before JSONB,
    after JSONB,
    app_version TEXT NOT NULL DEFAULT '0.3.0',
    correlation_id TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS ix_activity_at ON public.activity_log(at DESC);
CREATE INDEX IF NOT EXISTS ix_activity_actor_at ON public.activity_log(actor_id, at DESC);

CREATE OR REPLACE FUNCTION public.forbid_activity_mutation()
RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'activity_log is append-only';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS tr_activity_log_immutable ON public.activity_log;
CREATE TRIGGER tr_activity_log_immutable
    BEFORE UPDATE OR DELETE ON public.activity_log
    FOR EACH ROW EXECUTE FUNCTION public.forbid_activity_mutation();

-- Enable Supabase Realtime for live Daily Task Board & Admin Activity Monitor
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_publication WHERE pubname = 'supabase_realtime') THEN
        BEGIN
            ALTER PUBLICATION supabase_realtime ADD TABLE public.daily_tasks;
        EXCEPTION WHEN duplicate_object THEN NULL;
        END;
        BEGIN
            ALTER PUBLICATION supabase_realtime ADD TABLE public.activity_log;
        EXCEPTION WHEN duplicate_object THEN NULL;
        END;
    END IF;
END $$;
