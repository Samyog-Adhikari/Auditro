-- Persist ambiguous local documents with their private source for staff routing.
CREATE OR REPLACE FUNCTION public.submit_unrouted_check_result_with_source(
    p_client_id UUID,
    p_submitted_by UUID,
    p_gate TEXT,
    p_date_bs TEXT,
    p_rule_set_version TEXT,
    p_passed BOOLEAN,
    p_needs_verification BOOLEAN,
    p_blockers INTEGER,
    p_majors INTEGER,
    p_minors INTEGER,
    p_infos INTEGER,
    p_findings JSONB,
    p_submission_data JSONB,
    p_source_document JSONB,
    p_ocr_pages JSONB,
    p_extracted_fields JSONB,
    p_ticket_id UUID DEFAULT NULL,
    p_daily_task_id UUID DEFAULT NULL
)
RETURNS public.tickets
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_ticket public.tickets;
BEGIN
    IF p_passed OR p_needs_verification THEN
        RAISE EXCEPTION 'Unrouted submissions must be non-passing and not awaiting OCR verification';
    END IF;

    IF p_daily_task_id IS NOT NULL THEN
        v_ticket := public.submit_task_linked_check_result(
            p_client_id,
            p_submitted_by,
            p_gate,
            p_date_bs,
            p_rule_set_version,
            p_passed,
            p_needs_verification,
            p_blockers,
            p_majors,
            p_minors,
            p_infos,
            p_findings,
            p_submission_data,
            p_source_document,
            p_ocr_pages,
            p_extracted_fields,
            p_ticket_id,
            p_daily_task_id
        );
    ELSE
        v_ticket := public.submit_check_result_with_source(
            p_client_id,
            p_submitted_by,
            p_gate,
            p_date_bs,
            p_rule_set_version,
            p_passed,
            p_needs_verification,
            p_blockers,
            p_majors,
            p_minors,
            p_infos,
            p_findings,
            p_submission_data,
            p_source_document,
            p_ocr_pages,
            p_extracted_fields,
            p_ticket_id
        );
    END IF;

    UPDATE public.tickets
       SET status = 'Unrouted', updated_at = now()
     WHERE id = v_ticket.id
     RETURNING * INTO v_ticket;
    PERFORM public._log_activity(
        'ticket.unrouted', 'ticket', v_ticket.ticket_no, v_ticket.client_id,
        'Document requires manual client and gate routing'
    );
    RETURN v_ticket;
END;
$$;
REVOKE ALL ON FUNCTION public.submit_unrouted_check_result_with_source(
    UUID, UUID, TEXT, TEXT, TEXT, BOOLEAN, BOOLEAN, INTEGER, INTEGER, INTEGER, INTEGER,
    JSONB, JSONB, JSONB, JSONB, JSONB, UUID, UUID
) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.submit_unrouted_check_result_with_source(
    UUID, UUID, TEXT, TEXT, TEXT, BOOLEAN, BOOLEAN, INTEGER, INTEGER, INTEGER, INTEGER,
    JSONB, JSONB, JSONB, JSONB, JSONB, UUID, UUID
) TO authenticated;
