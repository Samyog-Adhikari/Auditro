-- Reassign every non-final Daily Task for one staff member atomically.
CREATE OR REPLACE FUNCTION public.handover_staff_daily_tasks(
    p_staff_id UUID,
    p_replacements JSONB,
    p_reason TEXT
)
RETURNS SETOF public.daily_tasks
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_assignment RECORD;
    v_task public.daily_tasks;
    v_replacement UUID;
    v_expected_count INTEGER;
    v_updated_count INTEGER := 0;
BEGIN
    IF NOT public.is_active_staff()
       OR public.current_staff_role() <> 'admin' THEN
        RAISE EXCEPTION 'Only an active Admin can hand over staff tasks';
    END IF;
    IF p_staff_id IS NULL OR p_staff_id = auth.uid() THEN
        RAISE EXCEPTION 'Choose another staff member for leave handover';
    END IF;
    IF length(btrim(COALESCE(p_reason, ''))) < 8 THEN
        RAISE EXCEPTION 'A clear handover reason is required';
    END IF;
    IF jsonb_typeof(p_replacements) <> 'object' THEN
        RAISE EXCEPTION 'Replacement owners must be provided for every task';
    END IF;

    PERFORM id
      FROM public.daily_tasks
     WHERE assigned_to = p_staff_id
       AND status IN ('Assigned', 'Claimed', 'InProgress', 'WaitingReview')
     ORDER BY id
     FOR UPDATE;
    SELECT count(*) INTO v_expected_count
      FROM public.daily_tasks
     WHERE assigned_to = p_staff_id
       AND status IN ('Assigned', 'Claimed', 'InProgress', 'WaitingReview');
    IF v_expected_count = 0 THEN
        RAISE EXCEPTION 'Selected staff member has no active tasks to hand over';
    END IF;
    IF jsonb_object_length(p_replacements) <> v_expected_count THEN
        RAISE EXCEPTION 'Replacement mapping must include every active task exactly once';
    END IF;

    FOR v_assignment IN SELECT key, value FROM jsonb_each_text(p_replacements) ORDER BY key
    LOOP
        IF v_assignment.key !~* '^[0-9a-f-]{36}$'
           OR v_assignment.value !~* '^[0-9a-f-]{36}$' THEN
            RAISE EXCEPTION 'Invalid task or replacement ID';
        END IF;
        v_replacement := v_assignment.value::UUID;
        SELECT * INTO v_task
          FROM public.daily_tasks
         WHERE id = v_assignment.key::UUID
           AND assigned_to = p_staff_id
           AND status IN ('Assigned', 'Claimed', 'InProgress', 'WaitingReview');
        IF v_task.id IS NULL THEN
            RAISE EXCEPTION 'Task mapping changed; refresh and review the handover';
        END IF;
        IF v_replacement = p_staff_id OR NOT EXISTS (
            SELECT 1 FROM public.profiles WHERE id = v_replacement AND is_active
        ) THEN
            RAISE EXCEPTION 'Replacement owner must be another active staff member';
        END IF;
    END LOOP;

    FOR v_assignment IN SELECT key, value FROM jsonb_each_text(p_replacements) ORDER BY key
    LOOP
        v_replacement := v_assignment.value::UUID;
        UPDATE public.daily_tasks
           SET assigned_to = v_replacement,
               assigned_by = auth.uid(),
               assignment_source = 'admin',
               assigned_at = now(),
               updated_at = now()
         WHERE id = v_assignment.key::UUID
           AND assigned_to = p_staff_id
           AND status IN ('Assigned', 'Claimed', 'InProgress', 'WaitingReview')
         RETURNING * INTO v_task;
        IF v_task.id IS NULL THEN
            RAISE EXCEPTION 'Task changed during leave handover';
        END IF;
        v_updated_count := v_updated_count + 1;
        PERFORM public._log_activity(
            'daily_task.leave_handover', 'daily_task', v_task.id::TEXT,
            v_task.client_id, 'Reassigned a Daily Task during leave handover',
            jsonb_build_object('assigned_to', p_staff_id),
            jsonb_build_object('assigned_to', v_replacement, 'reason', btrim(p_reason))
        );
        RETURN NEXT v_task;
    END LOOP;
    IF v_updated_count <> v_expected_count THEN
        RAISE EXCEPTION 'Leave handover did not reassign every active task';
    END IF;
    RETURN;
END;
$$;

REVOKE ALL ON FUNCTION public.handover_staff_daily_tasks(UUID, JSONB, TEXT)
    FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.handover_staff_daily_tasks(UUID, JSONB, TEXT)
    TO authenticated;
