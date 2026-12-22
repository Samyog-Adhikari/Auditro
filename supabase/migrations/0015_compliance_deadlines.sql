-- Store only partner/admin-entered, firm-approved compliance dates.
CREATE TABLE IF NOT EXISTS public.compliance_deadlines (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    client_id UUID NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
    obligation TEXT NOT NULL CHECK (obligation IN ('VAT', 'TDS', 'Payroll')),
    period_bs TEXT NOT NULL CHECK (period_bs ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'),
    due_date_bs TEXT NOT NULL CHECK (due_date_bs ~ '^[0-9]{4}-(0[1-9]|1[0-2])-([0-2][0-9]|3[0-2])$'),
    due_date_ad DATE NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'done', 'waived')),
    owner_id UUID REFERENCES public.profiles(id),
    source_note TEXT NOT NULL CHECK (length(btrim(source_note)) >= 8),
    daily_task_id UUID REFERENCES public.daily_tasks(id),
    ticket_id UUID REFERENCES public.tickets(id),
    created_by UUID NOT NULL REFERENCES public.profiles(id),
    completed_by UUID REFERENCES public.profiles(id),
    completed_at TIMESTAMPTZ,
    completion_reason TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (client_id, obligation, period_bs)
);

CREATE INDEX IF NOT EXISTS ix_compliance_deadlines_due
    ON public.compliance_deadlines(due_date_ad, status, client_id);
ALTER TABLE public.compliance_deadlines ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS compliance_deadlines_select ON public.compliance_deadlines;
CREATE POLICY compliance_deadlines_select ON public.compliance_deadlines
    FOR SELECT USING (
        public.current_staff_role() IN ('admin', 'partner', 'manager')
        OR public.has_client_access(client_id)
    );

DROP POLICY IF EXISTS compliance_deadlines_no_direct_write ON public.compliance_deadlines;
CREATE POLICY compliance_deadlines_no_direct_write ON public.compliance_deadlines
    FOR ALL USING (FALSE) WITH CHECK (FALSE);

CREATE OR REPLACE FUNCTION public.create_compliance_deadline(
    p_client_id UUID,
    p_obligation TEXT,
    p_period_bs TEXT,
    p_due_date_bs TEXT,
    p_due_date_ad DATE,
    p_owner_id UUID,
    p_source_note TEXT
)
RETURNS public.compliance_deadlines
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_actor public.profiles;
    v_deadline public.compliance_deadlines;
BEGIN
    SELECT * INTO v_actor FROM public.profiles WHERE id = auth.uid() AND is_active;
    IF v_actor.id IS NULL OR v_actor.role NOT IN ('admin', 'partner') THEN
        RAISE EXCEPTION 'Only an active Admin or Partner can configure due dates';
    END IF;
    IF p_obligation NOT IN ('VAT', 'TDS', 'Payroll')
       OR p_period_bs !~ '^[0-9]{4}-(0[1-9]|1[0-2])$'
       OR p_due_date_bs !~ '^[0-9]{4}-(0[1-9]|1[0-2])-([0-2][0-9]|3[0-2])$'
       OR p_due_date_ad IS NULL OR length(btrim(COALESCE(p_source_note, ''))) < 8 THEN
        RAISE EXCEPTION 'A valid approved deadline is required';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM public.clients WHERE id = p_client_id AND is_active) THEN
        RAISE EXCEPTION 'Active client not found';
    END IF;
    IF p_owner_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM public.profiles WHERE id = p_owner_id AND is_active
    ) THEN
        RAISE EXCEPTION 'Deadline owner must be active staff';
    END IF;

    INSERT INTO public.compliance_deadlines (
        client_id, obligation, period_bs, due_date_bs, due_date_ad,
        owner_id, source_note, created_by
    ) VALUES (
        p_client_id, p_obligation, p_period_bs, p_due_date_bs, p_due_date_ad,
        p_owner_id, btrim(p_source_note), auth.uid()
    ) RETURNING * INTO v_deadline;

    PERFORM public._log_activity(
        'compliance_deadline.created', 'compliance_deadline', v_deadline.id::TEXT,
        p_client_id, format('Configured %s deadline for BS %s', p_obligation, p_period_bs)
    );
    RETURN v_deadline;
END;
$$;

CREATE OR REPLACE FUNCTION public.complete_compliance_deadline(
    p_deadline_id UUID,
    p_reason TEXT
)
RETURNS public.compliance_deadlines
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_deadline public.compliance_deadlines;
BEGIN
    IF NOT public.is_active_staff()
       OR public.current_staff_role() NOT IN ('admin', 'manager', 'partner') THEN
        RAISE EXCEPTION 'Active manager or higher required';
    END IF;
    IF length(btrim(COALESCE(p_reason, ''))) < 8 THEN
        RAISE EXCEPTION 'Completion or override reason is required';
    END IF;
    SELECT * INTO v_deadline
      FROM public.compliance_deadlines
     WHERE id = p_deadline_id
     FOR UPDATE;
    IF v_deadline.id IS NULL THEN
        RAISE EXCEPTION 'Compliance deadline not found';
    END IF;
    IF public.current_staff_role() NOT IN ('admin', 'partner', 'manager')
       AND NOT public.has_client_access(v_deadline.client_id) THEN
        RAISE EXCEPTION 'Access denied for this client';
    END IF;
    IF v_deadline.status <> 'pending' THEN
        RAISE EXCEPTION 'Only a pending deadline can be completed';
    END IF;
    UPDATE public.compliance_deadlines
       SET status = 'done', completed_by = auth.uid(), completed_at = now(),
           completion_reason = btrim(p_reason)
     WHERE id = v_deadline.id
     RETURNING * INTO v_deadline;
    PERFORM public._log_activity(
        'compliance_deadline.completed', 'compliance_deadline', v_deadline.id::TEXT,
        v_deadline.client_id, format('Completed %s deadline for BS %s with documented reason',
            v_deadline.obligation, v_deadline.period_bs)
    );
    RETURN v_deadline;
END;
$$;

REVOKE ALL ON FUNCTION public.create_compliance_deadline(
    UUID, TEXT, TEXT, TEXT, DATE, UUID, TEXT
) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.create_compliance_deadline(
    UUID, TEXT, TEXT, TEXT, DATE, UUID, TEXT
) TO authenticated;
REVOKE ALL ON FUNCTION public.complete_compliance_deadline(UUID, TEXT) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.complete_compliance_deadline(UUID, TEXT) TO authenticated;
