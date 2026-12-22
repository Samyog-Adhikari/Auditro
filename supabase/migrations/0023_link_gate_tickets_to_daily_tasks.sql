-- Link a gate ticket and its Daily Task in the same submission transaction.
CREATE UNIQUE INDEX IF NOT EXISTS ux_daily_tasks_one_gate_ticket
    ON public.daily_tasks (ticket_id) WHERE ticket_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS ux_tickets_one_daily_task
    ON public.tickets (daily_task_id) WHERE daily_task_id IS NOT NULL;

CREATE OR REPLACE FUNCTION public.submit_task_linked_check_result(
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
SET search_path = public, storage
AS $$
DECLARE
    v_task public.daily_tasks;
    v_ticket public.tickets;
BEGIN
    IF p_daily_task_id IS NULL THEN
        RAISE EXCEPTION 'A gate task must be selected';
    END IF;
    IF NOT public.is_active_staff() OR p_submitted_by IS DISTINCT FROM auth.uid() THEN
        RAISE EXCEPTION 'Active staff submitter must match the signed-in user';
    END IF;

    SELECT * INTO v_task
      FROM public.daily_tasks
     WHERE id = p_daily_task_id
     FOR UPDATE;
    IF NOT FOUND
       OR v_task.assigned_to IS DISTINCT FROM auth.uid()
       OR v_task.status <> 'InProgress'
       OR v_task.gate = 'general'
       OR v_task.client_id IS DISTINCT FROM p_client_id
       OR v_task.gate IS DISTINCT FROM p_gate
       OR v_task.ticket_id IS DISTINCT FROM p_ticket_id THEN
        RAISE EXCEPTION 'Daily Task is not an eligible gate task for this staff member, client, and gate';
    END IF;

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

    IF v_task.ticket_id IS NULL THEN
        UPDATE public.tickets
           SET daily_task_id = p_daily_task_id
         WHERE id = v_ticket.id
         RETURNING * INTO v_ticket;
    END IF;
    UPDATE public.daily_tasks
       SET ticket_id = v_ticket.id,
           status = CASE WHEN v_ticket.status = 'ReadyForApproval'
                         THEN 'WaitingReview' ELSE 'InProgress' END,
           updated_at = now()
     WHERE id = p_daily_task_id;

    PERFORM public._log_activity(
        'task.gate_ticket_linked', 'daily_task', v_task.task_code, v_task.client_id,
        format('Linked gate ticket %s to %s', v_ticket.ticket_no, v_task.task_code)
    );
    RETURN v_ticket;
END;
$$;
REVOKE ALL ON FUNCTION public.submit_task_linked_check_result(
    UUID, UUID, TEXT, TEXT, TEXT, BOOLEAN, BOOLEAN, INTEGER, INTEGER, INTEGER, INTEGER,
    JSONB, JSONB, JSONB, JSONB, JSONB, UUID, UUID
) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.submit_task_linked_check_result(
    UUID, UUID, TEXT, TEXT, TEXT, BOOLEAN, BOOLEAN, INTEGER, INTEGER, INTEGER, INTEGER,
    JSONB, JSONB, JSONB, JSONB, JSONB, UUID, UUID
) TO authenticated;

CREATE OR REPLACE FUNCTION public.sync_linked_task_from_ticket()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_task public.daily_tasks;
    v_target_status TEXT;
BEGIN
    IF NEW.daily_task_id IS NULL OR OLD.status IS NOT DISTINCT FROM NEW.status THEN
        RETURN NEW;
    END IF;
    v_target_status := CASE
        WHEN NEW.status = 'ReadyForApproval' THEN 'WaitingReview'
        WHEN NEW.status = 'Released' THEN 'Done'
        WHEN NEW.status IN ('Failed', 'NeedsVerification', 'Returned', 'ReturnedBySenior')
            THEN 'InProgress'
        ELSE NULL
    END;
    IF v_target_status IS NULL THEN
        RETURN NEW;
    END IF;

    UPDATE public.daily_tasks
       SET status = v_target_status,
           completed_at = CASE WHEN v_target_status = 'Done' THEN now() ELSE NULL END,
           updated_at = now()
     WHERE id = NEW.daily_task_id
       AND status IS DISTINCT FROM v_target_status
     RETURNING * INTO v_task;
    IF FOUND THEN
        PERFORM public._log_activity(
            'task.gate_review_status_changed', 'daily_task', v_task.task_code,
            v_task.client_id,
            format('Linked ticket %s moved task to %s', NEW.ticket_no, v_target_status)
        );
    END IF;
    RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION public.sync_linked_task_from_ticket() FROM PUBLIC, anon, authenticated;
DROP TRIGGER IF EXISTS tr_sync_linked_task_from_ticket ON public.tickets;
CREATE TRIGGER tr_sync_linked_task_from_ticket
    AFTER UPDATE OF status ON public.tickets
    FOR EACH ROW
    EXECUTE FUNCTION public.sync_linked_task_from_ticket();

CREATE OR REPLACE FUNCTION public.enforce_daily_task_completion_rules()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
BEGIN
    IF NEW.status = 'Done' AND OLD.status IS DISTINCT FROM 'Done' THEN
        IF NEW.gate <> 'general' THEN
            IF NEW.ticket_id IS NULL OR NOT EXISTS (
                SELECT 1
                  FROM public.tickets t
                 WHERE t.id = NEW.ticket_id
                   AND t.daily_task_id = NEW.id
                   AND t.status = 'Released'
            ) THEN
                RAISE EXCEPTION 'Gate tasks finish when the linked ticket is released';
            END IF;
        ELSIF NEW.notes IS NOT DISTINCT FROM OLD.notes
           OR NULLIF(btrim(COALESCE(NEW.notes, '')), '') IS NULL THEN
            RAISE EXCEPTION 'A completion note is required for a general task';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION public.enforce_daily_task_completion_rules() FROM PUBLIC, anon, authenticated;
DROP TRIGGER IF EXISTS tr_enforce_daily_task_completion_rules ON public.daily_tasks;
CREATE TRIGGER tr_enforce_daily_task_completion_rules
    BEFORE UPDATE OF status ON public.daily_tasks
    FOR EACH ROW
    EXECUTE FUNCTION public.enforce_daily_task_completion_rules();
