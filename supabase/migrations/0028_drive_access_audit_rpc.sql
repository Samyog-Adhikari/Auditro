-- Keep Drive file access telemetry append-only and writeable only through a
-- small authenticated RPC. File IDs are not client data, and no URLs/tokens are stored.
REVOKE ALL ON TABLE public.drive_access_log FROM PUBLIC, anon, authenticated;
CREATE OR REPLACE FUNCTION public.log_drive_access_event(
    p_file_id TEXT,
    p_action TEXT,
    p_result TEXT,
    p_client_id UUID DEFAULT NULL,
    p_ticket_id UUID DEFAULT NULL
)
RETURNS UUID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_event_id UUID;
    v_logged_client_id UUID;
BEGIN
    IF NOT public.is_active_staff() THEN
        RAISE EXCEPTION 'Active staff access is required';
    END IF;
    IF p_file_id IS NULL OR p_file_id !~ '^[A-Za-z0-9_-]{1,200}$' THEN
        RAISE EXCEPTION 'Invalid Drive file ID';
    END IF;
    IF p_action IS NULL OR p_action NOT IN ('check', 'download', 'upload', 'revision_check') THEN
        RAISE EXCEPTION 'Invalid Drive access action';
    END IF;
    IF p_result IS NULL OR p_result NOT IN ('allowed', 'denied', 'changed', 'unavailable', 'uploaded') THEN
        RAISE EXCEPTION 'Invalid Drive access result';
    END IF;
    IF p_client_id IS NOT NULL
       AND p_result IN ('allowed', 'changed', 'uploaded')
       AND NOT public.has_client_access(p_client_id) THEN
        RAISE EXCEPTION 'Client access is not permitted';
    END IF;
    IF p_ticket_id IS NOT NULL AND NOT EXISTS (
        SELECT 1
          FROM public.tickets t
         WHERE t.id = p_ticket_id
           AND (p_client_id IS NULL OR t.client_id = p_client_id)
           AND (t.submitter_id = auth.uid() OR public.has_client_access(t.client_id))
    ) THEN
        RAISE EXCEPTION 'Ticket access is not permitted';
    END IF;

    INSERT INTO public.drive_access_log (actor_id, file_id, action, result, impersonated, ticket_id)
    VALUES (auth.uid(), p_file_id, p_action, p_result, FALSE, p_ticket_id)
    RETURNING id INTO v_event_id;

    IF p_client_id IS NOT NULL AND public.has_client_access(p_client_id) THEN
        v_logged_client_id := p_client_id;
    END IF;
    INSERT INTO public.activity_log (
        actor_id, actor_name, action, entity_type, entity_id, client_id, summary, after
    ) VALUES (
        auth.uid(),
        'staff',
        'drive_' || p_action,
        'drive_file',
        p_file_id,
        v_logged_client_id,
        'Drive ' || p_action || ' result: ' || p_result,
        jsonb_build_object('result', p_result, 'ticket_id', p_ticket_id)
    );
    RETURN v_event_id;
END;
$$;

REVOKE ALL ON FUNCTION public.log_drive_access_event(TEXT, TEXT, TEXT, UUID, UUID) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.log_drive_access_event(TEXT, TEXT, TEXT, UUID, UUID) TO authenticated;
