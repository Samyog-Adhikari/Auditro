-- Auditro v0.3 Row-Level Security (RLS) & Atomic RPCs for Supabase
-- Run after 0001_core_schema.sql

-- Helper functions
CREATE OR REPLACE FUNCTION public.is_active_staff()
RETURNS BOOLEAN
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public
AS $$
    SELECT EXISTS (
        SELECT 1 FROM public.profiles
        WHERE id = auth.uid() AND is_active = TRUE
    );
$$;

CREATE OR REPLACE FUNCTION public.current_staff_role()
RETURNS TEXT
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public
AS $$
    SELECT role FROM public.profiles
    WHERE id = auth.uid() AND is_active = TRUE
    LIMIT 1;
$$;

CREATE OR REPLACE FUNCTION public.has_client_access(p_client_id UUID)
RETURNS BOOLEAN
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public
AS $$
    SELECT public.is_active_staff() AND (
        public.current_staff_role() IN ('admin', 'partner')
        OR EXISTS (
            SELECT 1 FROM public.client_members cm
            WHERE cm.client_id = p_client_id AND cm.user_id = auth.uid()
        )
    );
$$;

-- Enable RLS on all public tables
ALTER TABLE public.profiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.clients ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.client_members ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.client_services ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.master_tasks ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.daily_tasks ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.task_comments ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ticket_sequences ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.tickets ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.mail_messages ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.rounds ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.submissions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ocr_pages ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.extracted_fields ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.findings ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.approvals ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.rule_sets ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.outputs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.layout_profiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.counterparties ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.history_facts ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.exceptions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.drive_sync_state ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.drive_access_log ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.activity_log ENABLE ROW LEVEL SECURITY;

-- Profiles: active staff can view active directory names; only admin edits roles
DROP POLICY IF EXISTS profiles_select_active ON public.profiles;
CREATE POLICY profiles_select_active ON public.profiles
    FOR SELECT USING (public.is_active_staff());

DROP POLICY IF EXISTS profiles_admin_all ON public.profiles;
CREATE POLICY profiles_admin_all ON public.profiles
    FOR ALL USING (public.current_staff_role() = 'admin')
    WITH CHECK (public.current_staff_role() = 'admin');

-- Daily Tasks: ALL active staff can SEE all rows (shared visibility of who picked/was assigned)
-- Direct UPDATE is denied; mutations go through atomic RPCs below.
DROP POLICY IF EXISTS daily_tasks_select_all_staff ON public.daily_tasks;
CREATE POLICY daily_tasks_select_all_staff ON public.daily_tasks
    FOR SELECT USING (public.is_active_staff());

-- Master Tasks: senior+ can view; admin/manager manage
DROP POLICY IF EXISTS master_tasks_select ON public.master_tasks;
CREATE POLICY master_tasks_select ON public.master_tasks
    FOR SELECT USING (
        public.is_active_staff()
        AND (
            public.current_staff_role() IN ('senior', 'manager', 'partner', 'admin')
            OR default_assignee_id = auth.uid()
        )
    );

DROP POLICY IF EXISTS master_tasks_admin_write ON public.master_tasks;
CREATE POLICY master_tasks_admin_write ON public.master_tasks
    FOR ALL USING (public.current_staff_role() IN ('admin', 'manager'))
    WITH CHECK (public.current_staff_role() IN ('admin', 'manager'));

-- Activity Log: append-only; admin and manager can read; no direct UPDATE/DELETE
DROP POLICY IF EXISTS activity_select_admin_manager ON public.activity_log;
CREATE POLICY activity_select_admin_manager ON public.activity_log
    FOR SELECT USING (public.current_staff_role() IN ('admin', 'manager'));

DROP POLICY IF EXISTS activity_insert_staff ON public.activity_log;
CREATE POLICY activity_insert_staff ON public.activity_log
    FOR INSERT WITH CHECK (public.is_active_staff());

-- Clients & services
DROP POLICY IF EXISTS clients_select ON public.clients;
CREATE POLICY clients_select ON public.clients
    FOR SELECT USING (
        public.current_staff_role() IN ('senior', 'manager', 'partner', 'admin')
        OR public.has_client_access(id)
    );

DROP POLICY IF EXISTS clients_senior_write ON public.clients;
CREATE POLICY clients_senior_write ON public.clients
    FOR ALL USING (public.current_staff_role() IN ('senior', 'manager', 'partner', 'admin'))
    WITH CHECK (public.current_staff_role() IN ('senior', 'manager', 'partner', 'admin'));

DROP POLICY IF EXISTS client_members_select ON public.client_members;
CREATE POLICY client_members_select ON public.client_members
    FOR SELECT USING (public.is_active_staff());

DROP POLICY IF EXISTS client_members_admin_write ON public.client_members;
CREATE POLICY client_members_admin_write ON public.client_members
    FOR ALL USING (public.current_staff_role() IN ('senior', 'manager', 'partner', 'admin'))
    WITH CHECK (public.current_staff_role() IN ('senior', 'manager', 'partner', 'admin'));

DROP POLICY IF EXISTS client_services_select ON public.client_services;
CREATE POLICY client_services_select ON public.client_services
    FOR SELECT USING (
        public.current_staff_role() IN ('senior', 'manager', 'partner', 'admin')
        OR public.has_client_access(client_id)
    );

DROP POLICY IF EXISTS client_services_write ON public.client_services;
CREATE POLICY client_services_write ON public.client_services
    FOR ALL USING (public.current_staff_role() IN ('senior', 'manager', 'partner', 'admin'))
    WITH CHECK (public.current_staff_role() IN ('senior', 'manager', 'partner', 'admin'));

-- Tickets & Gate data scoped by role + client membership
DROP POLICY IF EXISTS tickets_select ON public.tickets;
CREATE POLICY tickets_select ON public.tickets
    FOR SELECT USING (
        public.is_active_staff() AND (
            submitter_id = auth.uid()
            OR (public.current_staff_role() <> 'junior' AND public.has_client_access(client_id))
        )
    );

DROP POLICY IF EXISTS tickets_insert_staff ON public.tickets;
CREATE POLICY tickets_insert_staff ON public.tickets
    FOR INSERT WITH CHECK (
        public.is_active_staff() AND submitter_id = auth.uid()
    );

DROP POLICY IF EXISTS rule_sets_select ON public.rule_sets;
CREATE POLICY rule_sets_select ON public.rule_sets
    FOR SELECT USING (public.is_active_staff());

-- Atomic RPCs
CREATE OR REPLACE FUNCTION public._log_activity(
    p_action TEXT,
    p_entity_type TEXT,
    p_entity_id TEXT,
    p_client_id UUID,
    p_summary TEXT,
    p_before JSONB DEFAULT NULL,
    p_after JSONB DEFAULT NULL
)
RETURNS VOID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_name TEXT;
BEGIN
    SELECT COALESCE(full_name, 'system') INTO v_name
    FROM public.profiles WHERE id = auth.uid();

    INSERT INTO public.activity_log (
        actor_id, actor_name, action, entity_type, entity_id, client_id, summary, before, after
    ) VALUES (
        auth.uid(), COALESCE(v_name, 'system'), p_action, p_entity_type, p_entity_id,
        p_client_id, p_summary, p_before, p_after
    );
END;
$$;

CREATE OR REPLACE FUNCTION public.generate_daily_tasks(p_date_ad DATE, p_date_bs TEXT)
RETURNS INTEGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_rec RECORD;
    v_created INTEGER := 0;
    v_seq BIGINT;
    v_code TEXT;
BEGIN
    IF public.current_staff_role() NOT IN ('admin', 'manager') THEN
        RAISE EXCEPTION 'Only admin or manager can generate daily tasks';
    END IF;

    FOR v_rec IN
        SELECT * FROM public.master_tasks
        WHERE is_active = TRUE
          AND (
              recurrence = 'daily'
              OR (recurrence = 'weekly' AND COALESCE((due_rule->>'iso_weekday')::int, 0) = EXTRACT(ISODOW FROM p_date_ad)::int)
              OR (recurrence = 'monthly' AND COALESCE((due_rule->>'day_of_month')::int, 0) = EXTRACT(DAY FROM p_date_ad)::int)
          )
    LOOP
        IF NOT EXISTS (
            SELECT 1 FROM public.daily_tasks
            WHERE master_task_id = v_rec.id AND task_date_ad = p_date_ad
        ) THEN
            v_seq := nextval('public.daily_task_code_seq');
            v_code := 'DT-' || replace(p_date_bs, '-', '') || '-' || lpad(v_seq::text, 4, '0');
            INSERT INTO public.daily_tasks (
                task_code, master_task_id, task_date_ad, task_date_bs,
                title, description, client_id, gate, priority,
                status, assigned_to, assigned_by, assignment_source,
                assigned_at, created_by
            ) VALUES (
                v_code, v_rec.id, p_date_ad, p_date_bs,
                v_rec.title, v_rec.description, v_rec.client_id, v_rec.gate, v_rec.priority,
                CASE WHEN v_rec.default_assignee_id IS NOT NULL THEN 'Assigned' ELSE 'Open' END,
                v_rec.default_assignee_id,
                CASE WHEN v_rec.default_assignee_id IS NOT NULL THEN auth.uid() ELSE NULL END,
                CASE WHEN v_rec.default_assignee_id IS NOT NULL THEN 'admin' ELSE 'none' END,
                CASE WHEN v_rec.default_assignee_id IS NOT NULL THEN now() ELSE NULL END,
                auth.uid()
            );
            v_created := v_created + 1;
        END IF;
    END LOOP;

    PERFORM public._log_activity('task.daily_generated', 'daily_task_batch', p_date_bs, NULL,
        format('Generated %s daily tasks for %s', v_created, p_date_bs));
    RETURN v_created;
END;
$$;

CREATE OR REPLACE FUNCTION public.claim_task(p_task_id UUID)
RETURNS public.daily_tasks
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_row public.daily_tasks;
    v_owner_name TEXT;
BEGIN
    IF NOT public.is_active_staff() THEN
        RAISE EXCEPTION 'Inactive or unauthorized user';
    END IF;

    UPDATE public.daily_tasks
    SET assigned_to = auth.uid(),
        assigned_by = auth.uid(),
        assignment_source = 'self_pick',
        status = 'Claimed',
        assigned_at = now(),
        updated_at = now()
    WHERE id = p_task_id
      AND status = 'Open'
      AND assigned_to IS NULL
    RETURNING * INTO v_row;

    IF NOT FOUND THEN
        SELECT p.full_name INTO v_owner_name
        FROM public.daily_tasks dt
        LEFT JOIN public.profiles p ON p.id = dt.assigned_to
        WHERE dt.id = p_task_id;
        RAISE EXCEPTION 'TASK_ALREADY_CLAIMED: Task is already claimed or assigned to %', COALESCE(v_owner_name, 'another user');
    END IF;

    PERFORM public._log_activity('task.claimed', 'daily_task', v_row.task_code, v_row.client_id,
        format('Self-picked task %s', v_row.task_code));
    RETURN v_row;
END;
$$;

CREATE OR REPLACE FUNCTION public.assign_task(p_task_id UUID, p_assignee UUID, p_reason TEXT DEFAULT '')
RETURNS public.daily_tasks
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_row public.daily_tasks;
    v_prev UUID;
BEGIN
    IF public.current_staff_role() NOT IN ('admin', 'manager') THEN
        RAISE EXCEPTION 'Only admin or manager can assign tasks';
    END IF;

    SELECT assigned_to INTO v_prev FROM public.daily_tasks WHERE id = p_task_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Task not found';
    END IF;

    UPDATE public.daily_tasks
    SET assigned_to = p_assignee,
        assigned_by = auth.uid(),
        assignment_source = 'admin',
        status = 'Assigned',
        assigned_at = now(),
        updated_at = now()
    WHERE id = p_task_id
    RETURNING * INTO v_row;

    PERFORM public._log_activity(
        CASE WHEN v_prev IS NULL THEN 'task.assigned' ELSE 'task.reassigned' END,
        'daily_task', v_row.task_code, v_row.client_id,
        COALESCE(NULLIF(p_reason, ''), format('Assigned %s', v_row.task_code))
    );
    RETURN v_row;
END;
$$;

CREATE OR REPLACE FUNCTION public.release_task(p_task_id UUID, p_reason TEXT)
RETURNS public.daily_tasks
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_row public.daily_tasks;
BEGIN
    IF COALESCE(trim(p_reason), '') = '' THEN
        RAISE EXCEPTION 'A reason is required to release a task';
    END IF;

    SELECT * INTO v_row FROM public.daily_tasks WHERE id = p_task_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Task not found';
    END IF;

    IF v_row.assigned_to <> auth.uid() AND public.current_staff_role() NOT IN ('admin', 'manager') THEN
        RAISE EXCEPTION 'Only the assignee or admin/manager can release this task';
    END IF;

    UPDATE public.daily_tasks
    SET assigned_to = NULL,
        assigned_by = NULL,
        assignment_source = 'none',
        status = 'Open',
        assigned_at = NULL,
        updated_at = now()
    WHERE id = p_task_id
    RETURNING * INTO v_row;

    PERFORM public._log_activity('task.released', 'daily_task', v_row.task_code, v_row.client_id, p_reason);
    RETURN v_row;
END;
$$;

CREATE OR REPLACE FUNCTION public.next_ticket_no(p_bs_year INTEGER)
RETURNS TEXT
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_num INTEGER;
BEGIN
    INSERT INTO public.ticket_sequences (bs_year, last_number)
    VALUES (p_bs_year, 1)
    ON CONFLICT (bs_year) DO UPDATE
        SET last_number = public.ticket_sequences.last_number + 1
    RETURNING last_number INTO v_num;

    RETURN format('QG-%s-%s', p_bs_year, lpad(v_num::text, 4, '0'));
END;
$$;

CREATE OR REPLACE FUNCTION public.transition_daily_task(
    p_task_id UUID,
    p_to_status TEXT,
    p_note TEXT DEFAULT ''
)
RETURNS public.daily_tasks
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_row public.daily_tasks;
BEGIN
    SELECT * INTO v_row FROM public.daily_tasks WHERE id = p_task_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Task not found';
    END IF;

    IF v_row.assigned_to <> auth.uid() AND public.current_staff_role() NOT IN ('admin', 'manager') THEN
        RAISE EXCEPTION 'Only the assignee or admin/manager can update this task';
    END IF;

    UPDATE public.daily_tasks
    SET status = p_to_status,
        started_at = CASE WHEN p_to_status = 'InProgress' AND started_at IS NULL THEN now() ELSE started_at END,
        completed_at = CASE WHEN p_to_status IN ('Done', 'Cancelled') THEN now() ELSE completed_at END,
        notes = COALESCE(NULLIF(p_note, ''), notes),
        updated_at = now()
    WHERE id = p_task_id
    RETURNING * INTO v_row;

    PERFORM public._log_activity('task.status_changed', 'daily_task', v_row.task_code, v_row.client_id,
        format('Task %s -> %s', v_row.task_code, p_to_status));
    RETURN v_row;
END;
$$;

CREATE OR REPLACE FUNCTION public.transition_ticket(
    p_ticket_id UUID,
    p_to_status TEXT,
    p_reason TEXT DEFAULT ''
)
RETURNS public.tickets
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_row public.tickets;
BEGIN
    SELECT * INTO v_row FROM public.tickets WHERE id = p_ticket_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Ticket not found';
    END IF;

    IF NOT public.has_client_access(v_row.client_id) AND v_row.submitter_id <> auth.uid() THEN
        RAISE EXCEPTION 'Access denied for this client ticket';
    END IF;

    UPDATE public.tickets
    SET status = p_to_status,
        closed_at = CASE WHEN p_to_status IN ('Released', 'Rejected', 'Cancelled') THEN now() ELSE closed_at END,
        updated_at = now()
    WHERE id = p_ticket_id
    RETURNING * INTO v_row;

    PERFORM public._log_activity('ticket.status_changed', 'ticket', v_row.ticket_no, v_row.client_id,
        COALESCE(NULLIF(p_reason, ''), format('Ticket %s -> %s', v_row.ticket_no, p_to_status)));
    RETURN v_row;
END;
$$;

CREATE OR REPLACE FUNCTION public.approve_ticket(p_ticket_id UUID, p_comment TEXT DEFAULT '')
RETURNS public.tickets
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_row public.tickets;
    v_role TEXT;
BEGIN
    v_role := public.current_staff_role();
    IF v_role NOT IN ('senior', 'manager', 'partner', 'admin') THEN
        RAISE EXCEPTION 'Insufficient role to approve tickets';
    END IF;

    SELECT * INTO v_row FROM public.tickets WHERE id = p_ticket_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Ticket not found';
    END IF;

    IF v_row.submitter_id = auth.uid() THEN
        RAISE EXCEPTION 'Submitter cannot approve their own ticket';
    END IF;

    IF NOT public.has_client_access(v_row.client_id) THEN
        RAISE EXCEPTION 'Approver lacks Drive/client access';
    END IF;

    INSERT INTO public.approvals (ticket_id, step_no, required_role, approver_id, decision, comment)
    VALUES (p_ticket_id, v_row.current_round, v_role, auth.uid(), 'approved', p_comment);

    UPDATE public.tickets
    SET status = 'Approved',
        updated_at = now()
    WHERE id = p_ticket_id
    RETURNING * INTO v_row;

    PERFORM public._log_activity('ticket.approved', 'ticket', v_row.ticket_no, v_row.client_id,
        COALESCE(NULLIF(p_comment, ''), format('Approved %s', v_row.ticket_no)));
    RETURN v_row;
END;
$$;

CREATE OR REPLACE FUNCTION public.waive_finding(
    p_finding_id UUID,
    p_reason TEXT,
    p_expires_at TIMESTAMPTZ DEFAULT NULL
)
RETURNS UUID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_finding public.findings;
    v_ticket public.tickets;
    v_exc_id UUID;
BEGIN
    IF public.current_staff_role() NOT IN ('senior', 'manager', 'partner', 'admin') THEN
        RAISE EXCEPTION 'Only senior+ can waive findings';
    END IF;
    IF COALESCE(trim(p_reason), '') = '' THEN
        RAISE EXCEPTION 'Waiver reason is required';
    END IF;

    SELECT * INTO v_finding FROM public.findings WHERE id = p_finding_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Finding not found';
    END IF;

    IF v_finding.severity = 'blocker' AND v_finding.rule_id NOT LIKE 'HIST-%' THEN
        RAISE EXCEPTION 'Arithmetic or identity Blockers cannot be waived';
    END IF;

    SELECT t.* INTO v_ticket
    FROM public.rounds r
    JOIN public.tickets t ON t.id = r.ticket_id
    WHERE r.id = v_finding.round_id;

    INSERT INTO public.exceptions (
        client_id, gate, rule_id, scope_key, reason, created_by, approved_by, expires_at
    ) VALUES (
        v_ticket.client_id, v_ticket.gate, v_finding.rule_id, v_finding.rule_id,
        p_reason, auth.uid(), auth.uid(), p_expires_at
    ) RETURNING id INTO v_exc_id;

    PERFORM public._log_activity('finding.waived', 'finding', v_finding.rule_id, v_ticket.client_id, p_reason);
    RETURN v_exc_id;
END;
$$;
