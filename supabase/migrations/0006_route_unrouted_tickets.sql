-- Route an intake ticket to an accessible client and a supported gate atomically.
ALTER TABLE public.tickets
    DROP CONSTRAINT IF EXISTS tickets_status_check;
ALTER TABLE public.tickets
    ADD CONSTRAINT tickets_status_check CHECK (status IN (
        'Submitted', 'Received', 'Parsed', 'NeedsVerification', 'Unrouted',
        'Failed', 'ReadyForApproval', 'Approved', 'Returned', 'Released',
        'Rejected', 'Ingesting', 'Unreadable', 'Extracting', 'AutoChecking',
        'GatePassed', 'SeniorReview', 'ReturnedBySenior', 'AwaitingFinalApproval',
        'Cancelled', 'Error'
    ));

CREATE OR REPLACE FUNCTION public.route_unrouted_ticket(
    p_ticket_id UUID,
    p_client_id UUID,
    p_gate TEXT
)
RETURNS public.tickets
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_row public.tickets;
BEGIN
    IF NOT public.is_active_staff() THEN
        RAISE EXCEPTION 'Only active staff can route tickets';
    END IF;
    IF p_gate IS NULL
       OR p_gate NOT IN ('bill', 'vat', 'tds', 'ledger', 'bank', 'payroll', 'itr', 'mail') THEN
        RAISE EXCEPTION 'Unsupported ticket gate';
    END IF;
    IF NOT public.has_client_access(p_client_id) THEN
        RAISE EXCEPTION 'Access denied for the selected client';
    END IF;

    SELECT * INTO v_row
    FROM public.tickets
    WHERE id = p_ticket_id
    FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Ticket not found';
    END IF;
    IF v_row.status <> 'Unrouted' THEN
        RAISE EXCEPTION 'Only Unrouted tickets can be routed';
    END IF;

    UPDATE public.tickets
    SET client_id = p_client_id,
        gate = p_gate,
        status = 'Parsed',
        updated_at = now()
    WHERE id = p_ticket_id
    RETURNING * INTO v_row;

    PERFORM public._log_activity(
        'ticket.routed', 'ticket', v_row.ticket_no, v_row.client_id,
        format('Routed %s to #%s', v_row.ticket_no, p_gate),
        jsonb_build_object('status', 'Unrouted'),
        jsonb_build_object('status', 'Parsed', 'gate', p_gate)
    );
    RETURN v_row;
END;
$$;

REVOKE EXECUTE ON FUNCTION public.route_unrouted_ticket(UUID, UUID, TEXT) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.route_unrouted_ticket(UUID, UUID, TEXT) TO authenticated;
