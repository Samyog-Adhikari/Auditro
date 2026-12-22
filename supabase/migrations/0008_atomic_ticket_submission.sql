-- Persist a desktop check as one ticket, round, submission, findings, and audit event.
CREATE OR REPLACE FUNCTION public.submit_check_result(
    p_client_id UUID,
    p_submitted_by UUID,
    p_gate TEXT,
    p_date_bs TEXT,
    p_rule_set_version TEXT,
    p_passed BOOLEAN,
    p_blockers INTEGER,
    p_majors INTEGER,
    p_minors INTEGER,
    p_infos INTEGER,
    p_findings JSONB,
    p_submission_data JSONB
)
RETURNS public.tickets
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_ticket public.tickets;
    v_round public.rounds;
    v_finding JSONB;
    v_ticket_no TEXT;
    v_bs_year INTEGER;
BEGIN
    IF NOT public.is_active_staff() THEN
        RAISE EXCEPTION 'Only active staff can submit a check result';
    END IF;
    IF p_passed IS NULL
       OR p_blockers IS NULL OR p_majors IS NULL OR p_minors IS NULL OR p_infos IS NULL THEN
        RAISE EXCEPTION 'Check result and finding counts are required';
    END IF;
    IF p_submitted_by IS DISTINCT FROM auth.uid() THEN
        RAISE EXCEPTION 'Ticket submitter must match the signed-in user';
    END IF;
    IF p_gate IS NULL
       OR p_gate NOT IN ('bill', 'vat', 'tds', 'ledger', 'bank', 'payroll', 'itr', 'mail') THEN
        RAISE EXCEPTION 'Unsupported ticket gate';
    END IF;
    IF NOT public.has_client_access(p_client_id) THEN
        RAISE EXCEPTION 'Access denied for the selected client';
    END IF;
    IF p_date_bs IS NULL OR p_date_bs !~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$' THEN
        RAISE EXCEPTION 'A valid BS date is required';
    END IF;
    IF p_blockers < 0 OR p_majors < 0 OR p_minors < 0 OR p_infos < 0 THEN
        RAISE EXCEPTION 'Finding counts cannot be negative';
    END IF;
    IF p_passed AND (p_blockers > 0 OR p_majors > 0) THEN
        RAISE EXCEPTION 'A passing result cannot contain blockers or major findings';
    END IF;
    IF jsonb_typeof(COALESCE(p_findings, '[]'::jsonb)) <> 'array' THEN
        RAISE EXCEPTION 'Findings must be a JSON array';
    END IF;

    v_bs_year := split_part(p_date_bs, '-', 1)::INTEGER;
    v_ticket_no := public.next_ticket_no(v_bs_year);
    INSERT INTO public.tickets (
        ticket_no, gate, origin, client_id, submitter_id, status,
        current_round, rule_set_version
    ) VALUES (
        v_ticket_no, p_gate, 'desktop', p_client_id, auth.uid(),
        CASE WHEN p_passed THEN 'ReadyForApproval' ELSE 'Failed' END,
        1, p_rule_set_version
    )
    RETURNING * INTO v_ticket;

    INSERT INTO public.rounds (
        ticket_id, round_no, submitted_by, rule_set_version, result,
        blockers, majors, minors, infos, checked_at
    ) VALUES (
        v_ticket.id, 1, auth.uid(), p_rule_set_version,
        CASE WHEN p_passed THEN 'passed' ELSE 'failed' END,
        p_blockers, p_majors, p_minors, p_infos, now()
    )
    RETURNING * INTO v_round;

    IF p_submission_data IS NOT NULL THEN
        INSERT INTO public.submissions (round_id, gate, data)
        VALUES (v_round.id, p_gate, p_submission_data);
    END IF;

    FOR v_finding IN SELECT value FROM jsonb_array_elements(COALESCE(p_findings, '[]'::jsonb))
    LOOP
        INSERT INTO public.findings (
            round_id, rule_id, severity, message, fix_hint, location,
            wiki_ref, status_vs_previous, details
        ) VALUES (
            v_round.id,
            v_finding->>'rule_id',
            v_finding->>'severity',
            v_finding->>'message',
            NULLIF(v_finding->>'fix_hint', ''),
            NULLIF(v_finding->'location', 'null'::jsonb),
            NULLIF(v_finding->>'wiki_ref', ''),
            COALESCE(v_finding->>'status_vs_previous', 'new'),
            jsonb_strip_nulls(jsonb_build_object(
                'references', v_finding->'references',
                'evidence_confidence', v_finding->'evidence_confidence'
            ))
        );
    END LOOP;

    PERFORM public._log_activity(
        'ticket.submitted', 'ticket', v_ticket.ticket_no, v_ticket.client_id,
        format('Submitted %s for #%s check', v_ticket.ticket_no, p_gate)
    );
    RETURN v_ticket;
END;
$$;

REVOKE EXECUTE ON FUNCTION public.submit_check_result(
    UUID, UUID, TEXT, TEXT, TEXT, BOOLEAN, INTEGER, INTEGER, INTEGER, INTEGER, JSONB, JSONB
) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.submit_check_result(
    UUID, UUID, TEXT, TEXT, TEXT, BOOLEAN, INTEGER, INTEGER, INTEGER, INTEGER, JSONB, JSONB
) TO authenticated;
