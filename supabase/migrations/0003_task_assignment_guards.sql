-- Tighten manager assignment so reassignment has an audit reason and only
-- active staff can receive an unfinished daily task.
CREATE OR REPLACE FUNCTION public.assign_task(p_task_id UUID, p_assignee UUID, p_reason TEXT DEFAULT '')
RETURNS public.daily_tasks
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_row public.daily_tasks;
    v_prev UUID;
    v_status TEXT;
    v_reason TEXT := NULLIF(btrim(COALESCE(p_reason, '')), '');
BEGIN
    IF public.current_staff_role() IS NULL
       OR public.current_staff_role() NOT IN ('admin', 'manager') THEN
        RAISE EXCEPTION 'Only admin or manager can assign tasks';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM public.profiles
        WHERE id = p_assignee AND is_active = TRUE
    ) THEN
        RAISE EXCEPTION 'Assignee must be an active staff member';
    END IF;

    SELECT assigned_to, status INTO v_prev, v_status
    FROM public.daily_tasks
    WHERE id = p_task_id
    FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Task not found';
    END IF;
    IF v_status IN ('Done', 'Cancelled') THEN
        RAISE EXCEPTION 'Completed or cancelled tasks cannot be assigned';
    END IF;
    IF v_prev = p_assignee THEN
        SELECT * INTO v_row FROM public.daily_tasks WHERE id = p_task_id;
        RETURN v_row;
    END IF;
    IF v_prev IS NOT NULL AND v_reason IS NULL THEN
        RAISE EXCEPTION 'A reason is required when reassigning a task';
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
        COALESCE(v_reason, format('Assigned %s', v_row.task_code))
    );
    RETURN v_row;
END;
$$;

REVOKE EXECUTE ON FUNCTION public.assign_task(UUID, UUID, TEXT) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.assign_task(UUID, UUID, TEXT) TO authenticated;
