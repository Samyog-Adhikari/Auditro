-- Enforce ticket review transitions in dedicated RPCs and persist approvals.
CREATE OR REPLACE FUNCTION public.approve_ticket(p_ticket_id UUID, p_comment TEXT DEFAULT '')
RETURNS public.tickets
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_row public.tickets;
    v_role TEXT := public.current_staff_role();
BEGIN
    IF v_role IS NULL OR v_role NOT IN ('senior', 'manager', 'partner', 'admin') THEN
        RAISE EXCEPTION 'Insufficient role to approve tickets';
    END IF;

    SELECT * INTO v_row FROM public.tickets WHERE id = p_ticket_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Ticket not found';
    END IF;
    IF v_row.status <> 'ReadyForApproval' THEN
        RAISE EXCEPTION 'Only ReadyForApproval tickets can be approved';
    END IF;
    IF v_row.submitter_id = auth.uid() THEN
        RAISE EXCEPTION 'Submitter cannot approve their own ticket';
    END IF;
    IF NOT public.has_client_access(v_row.client_id) THEN
        RAISE EXCEPTION 'Approver lacks access to this client';
    END IF;

    INSERT INTO public.approvals (
        ticket_id, step_no, required_role, approver_id, decision, comment
    ) VALUES (
        p_ticket_id, v_row.current_round, v_role, auth.uid(), 'approved', NULLIF(btrim(p_comment), '')
    );

    UPDATE public.tickets
    SET status = 'Approved', updated_at = now()
    WHERE id = p_ticket_id
    RETURNING * INTO v_row;

    PERFORM public._log_activity(
        'ticket.approved', 'ticket', v_row.ticket_no, v_row.client_id,
        COALESCE(NULLIF(btrim(p_comment), ''), format('Approved %s', v_row.ticket_no))
    );
    RETURN v_row;
END;
$$;

CREATE OR REPLACE FUNCTION public.return_ticket(p_ticket_id UUID, p_reason TEXT)
RETURNS public.tickets
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_row public.tickets;
    v_role TEXT := public.current_staff_role();
    v_reason TEXT := NULLIF(btrim(COALESCE(p_reason, '')), '');
BEGIN
    IF v_role IS NULL OR v_role NOT IN ('senior', 'manager', 'partner', 'admin') THEN
        RAISE EXCEPTION 'Only senior or higher staff can return tickets';
    END IF;
    IF v_reason IS NULL THEN
        RAISE EXCEPTION 'A return reason is required';
    END IF;

    SELECT * INTO v_row FROM public.tickets WHERE id = p_ticket_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Ticket not found';
    END IF;
    IF v_row.status <> 'ReadyForApproval' THEN
        RAISE EXCEPTION 'Only ReadyForApproval tickets can be returned';
    END IF;
    IF NOT public.has_client_access(v_row.client_id) THEN
        RAISE EXCEPTION 'Reviewer lacks access to this client';
    END IF;

    UPDATE public.tickets
    SET status = 'Returned', updated_at = now()
    WHERE id = p_ticket_id
    RETURNING * INTO v_row;

    PERFORM public._log_activity(
        'ticket.returned', 'ticket', v_row.ticket_no, v_row.client_id, v_reason
    );
    RETURN v_row;
END;
$$;

CREATE OR REPLACE FUNCTION public.release_ticket(p_ticket_id UUID)
RETURNS public.tickets
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_row public.tickets;
    v_role TEXT := public.current_staff_role();
BEGIN
    IF v_role IS NULL OR v_role NOT IN ('senior', 'manager', 'partner', 'admin') THEN
        RAISE EXCEPTION 'Only senior or higher staff can release tickets';
    END IF;

    SELECT * INTO v_row FROM public.tickets WHERE id = p_ticket_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Ticket not found';
    END IF;
    IF v_row.status <> 'Approved' THEN
        RAISE EXCEPTION 'Only Approved tickets can be released';
    END IF;
    IF NOT public.has_client_access(v_row.client_id) THEN
        RAISE EXCEPTION 'Reviewer lacks access to this client';
    END IF;

    UPDATE public.tickets
    SET status = 'Released', closed_at = now(), updated_at = now()
    WHERE id = p_ticket_id
    RETURNING * INTO v_row;

    PERFORM public._log_activity(
        'ticket.released', 'ticket', v_row.ticket_no, v_row.client_id,
        format('Released %s', v_row.ticket_no)
    );
    RETURN v_row;
END;
$$;

REVOKE EXECUTE ON FUNCTION public.approve_ticket(UUID, TEXT) FROM PUBLIC, anon;
REVOKE EXECUTE ON FUNCTION public.return_ticket(UUID, TEXT) FROM PUBLIC, anon;
REVOKE EXECUTE ON FUNCTION public.release_ticket(UUID) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.approve_ticket(UUID, TEXT) TO authenticated;
GRANT EXECUTE ON FUNCTION public.return_ticket(UUID, TEXT) TO authenticated;
GRANT EXECUTE ON FUNCTION public.release_ticket(UUID) TO authenticated;
