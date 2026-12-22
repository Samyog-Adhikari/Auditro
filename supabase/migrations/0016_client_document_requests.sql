-- Track requested documents and reminder drafts without sending mail from the app.
CREATE TABLE IF NOT EXISTS public.client_document_requests (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    client_id UUID NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
    document_kind TEXT NOT NULL CHECK (length(btrim(document_kind)) BETWEEN 1 AND 100),
    period_bs TEXT CHECK (period_bs IS NULL OR period_bs ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'),
    request_date_ad DATE NOT NULL DEFAULT (now() AT TIME ZONE 'Asia/Kathmandu')::DATE,
    due_date_bs TEXT CHECK (
        due_date_bs IS NULL OR
        due_date_bs ~ '^[0-9]{4}-(0[1-9]|1[0-2])-([0-2][0-9]|3[0-2])$'
    ),
    due_date_ad DATE,
    owner_id UUID NOT NULL REFERENCES public.profiles(id),
    status TEXT NOT NULL DEFAULT 'waiting'
        CHECK (status IN ('waiting', 'received', 'waived', 'cancelled')),
    reminder_draft TEXT NOT NULL CHECK (length(btrim(reminder_draft)) > 0),
    daily_task_id UUID REFERENCES public.daily_tasks(id),
    ticket_id UUID REFERENCES public.tickets(id),
    created_by UUID NOT NULL REFERENCES public.profiles(id),
    received_by UUID REFERENCES public.profiles(id),
    received_at TIMESTAMPTZ,
    close_reason TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_client_document_requests_scope
    ON public.client_document_requests(client_id, status, created_at DESC);
ALTER TABLE public.client_document_requests ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS client_document_requests_select ON public.client_document_requests;
CREATE POLICY client_document_requests_select ON public.client_document_requests
    FOR SELECT USING (
        public.current_staff_role() IN ('admin', 'partner', 'manager')
        OR public.has_client_access(client_id)
    );
DROP POLICY IF EXISTS client_document_requests_no_direct_write
    ON public.client_document_requests;
CREATE POLICY client_document_requests_no_direct_write ON public.client_document_requests
    FOR ALL USING (FALSE) WITH CHECK (FALSE);

CREATE OR REPLACE FUNCTION public.create_client_document_request(
    p_client_id UUID,
    p_document_kind TEXT,
    p_period_bs TEXT,
    p_due_date_bs TEXT,
    p_due_date_ad DATE,
    p_owner_id UUID,
    p_reminder_draft TEXT,
    p_daily_task_id UUID,
    p_ticket_id UUID
)
RETURNS public.client_document_requests
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_request public.client_document_requests;
BEGIN
    IF NOT public.is_active_staff() THEN
        RAISE EXCEPTION 'Active staff required';
    END IF;
    IF NOT public.has_client_access(p_client_id) THEN
        RAISE EXCEPTION 'Access denied for this client';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM public.clients WHERE id = p_client_id AND is_active) THEN
        RAISE EXCEPTION 'Active client not found';
    END IF;
    IF length(btrim(COALESCE(p_document_kind, ''))) NOT BETWEEN 1 AND 100
       OR length(btrim(COALESCE(p_reminder_draft, ''))) = 0 THEN
        RAISE EXCEPTION 'Document type and reminder draft are required';
    END IF;
    IF p_period_bs IS NOT NULL
       AND p_period_bs !~ '^[0-9]{4}-(0[1-9]|1[0-2])$' THEN
        RAISE EXCEPTION 'Invalid BS period';
    END IF;
    IF (p_due_date_bs IS NULL) <> (p_due_date_ad IS NULL) THEN
        RAISE EXCEPTION 'BS and AD due dates must be supplied together';
    END IF;
    IF p_due_date_bs IS NOT NULL
       AND p_due_date_bs !~ '^[0-9]{4}-(0[1-9]|1[0-2])-([0-2][0-9]|3[0-2])$' THEN
        RAISE EXCEPTION 'Invalid BS due date';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM public.profiles WHERE id = p_owner_id AND is_active) THEN
        RAISE EXCEPTION 'Request owner must be active';
    END IF;
    IF p_daily_task_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM public.daily_tasks
         WHERE id = p_daily_task_id AND client_id = p_client_id
    ) THEN
        RAISE EXCEPTION 'Linked task does not belong to this client';
    END IF;
    IF p_ticket_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM public.tickets
         WHERE id = p_ticket_id AND client_id = p_client_id
    ) THEN
        RAISE EXCEPTION 'Linked ticket does not belong to this client';
    END IF;

    INSERT INTO public.client_document_requests (
        client_id, document_kind, period_bs, due_date_bs, due_date_ad,
        owner_id, reminder_draft, daily_task_id, ticket_id, created_by
    ) VALUES (
        p_client_id, btrim(p_document_kind), p_period_bs, p_due_date_bs, p_due_date_ad,
        p_owner_id, p_reminder_draft, p_daily_task_id, p_ticket_id, auth.uid()
    ) RETURNING * INTO v_request;
    PERFORM public._log_activity(
        'client_document_request.created', 'client_document_request', v_request.id::TEXT,
        p_client_id, 'Created a client document request'
    );
    RETURN v_request;
END;
$$;

CREATE OR REPLACE FUNCTION public.transition_client_document_request(
    p_request_id UUID,
    p_status TEXT,
    p_reason TEXT
)
RETURNS public.client_document_requests
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_request public.client_document_requests;
BEGIN
    IF NOT public.is_active_staff() THEN
        RAISE EXCEPTION 'Active staff required';
    END IF;
    IF p_status NOT IN ('received', 'waived', 'cancelled') THEN
        RAISE EXCEPTION 'Unsupported document request state';
    END IF;
    SELECT * INTO v_request
      FROM public.client_document_requests
     WHERE id = p_request_id
     FOR UPDATE;
    IF v_request.id IS NULL THEN
        RAISE EXCEPTION 'Document request not found';
    END IF;
    IF NOT public.has_client_access(v_request.client_id) THEN
        RAISE EXCEPTION 'Access denied for this client';
    END IF;
    IF v_request.status <> 'waiting' THEN
        RAISE EXCEPTION 'Only a waiting document request can change state';
    END IF;
    IF p_status IN ('waived', 'cancelled')
       AND length(btrim(COALESCE(p_reason, ''))) < 8 THEN
        RAISE EXCEPTION 'Waive or cancel reason is required';
    END IF;
    UPDATE public.client_document_requests
       SET status = p_status,
           received_by = CASE WHEN p_status = 'received' THEN auth.uid() ELSE NULL END,
           received_at = CASE WHEN p_status = 'received' THEN now() ELSE NULL END,
           close_reason = CASE WHEN p_status IN ('waived', 'cancelled') THEN btrim(p_reason) ELSE '' END,
           updated_at = now()
     WHERE id = v_request.id
     RETURNING * INTO v_request;
    PERFORM public._log_activity(
        'client_document_request.' || p_status,
        'client_document_request', v_request.id::TEXT, v_request.client_id,
        CASE WHEN p_status = 'received'
            THEN 'Marked a requested client document received'
            ELSE format('Changed a client document request to %s', p_status)
        END
    );
    RETURN v_request;
END;
$$;

REVOKE ALL ON FUNCTION public.create_client_document_request(
    UUID, TEXT, TEXT, TEXT, DATE, UUID, TEXT, UUID, UUID
) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.create_client_document_request(
    UUID, TEXT, TEXT, TEXT, DATE, UUID, TEXT, UUID, UUID
) TO authenticated;
REVOKE ALL ON FUNCTION public.transition_client_document_request(UUID, TEXT, TEXT)
    FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.transition_client_document_request(UUID, TEXT, TEXT)
    TO authenticated;
