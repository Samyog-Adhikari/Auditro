-- Allow managers to schedule a non-recurring catalogue item for one chosen day.
CREATE OR REPLACE FUNCTION public.create_daily_task_from_master(
    p_master_task_id UUID,
    p_date_ad DATE,
    p_date_bs TEXT
)
RETURNS public.daily_tasks
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_master public.master_tasks;
    v_row public.daily_tasks;
    v_seq BIGINT;
    v_code TEXT;
BEGIN
    IF public.current_staff_role() IS NULL
       OR public.current_staff_role() NOT IN ('admin', 'manager') THEN
        RAISE EXCEPTION 'Only admin or manager can add one-off Daily Tasks';
    END IF;

    SELECT * INTO v_master
    FROM public.master_tasks
    WHERE id = p_master_task_id
      AND is_active = TRUE
      AND recurrence = 'none'
    FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Choose an active Master Task with no recurrence';
    END IF;

    SELECT * INTO v_row
    FROM public.daily_tasks
    WHERE master_task_id = p_master_task_id
      AND task_date_ad = p_date_ad;
    IF FOUND THEN
        RETURN v_row;
    END IF;

    v_seq := nextval('public.daily_task_code_seq');
    v_code := 'DT-' || replace(p_date_bs, '-', '') || '-' || lpad(v_seq::text, 4, '0');
    INSERT INTO public.daily_tasks (
        task_code, master_task_id, task_date_ad, task_date_bs,
        title, description, client_id, gate, priority,
        status, assigned_to, assigned_by, assignment_source,
        assigned_at, created_by
    ) VALUES (
        v_code, v_master.id, p_date_ad, p_date_bs,
        v_master.title, v_master.description, v_master.client_id, v_master.gate, v_master.priority,
        CASE WHEN v_master.default_assignee_id IS NOT NULL THEN 'Assigned' ELSE 'Open' END,
        v_master.default_assignee_id,
        CASE WHEN v_master.default_assignee_id IS NOT NULL THEN auth.uid() ELSE NULL END,
        CASE WHEN v_master.default_assignee_id IS NOT NULL THEN 'admin' ELSE 'none' END,
        CASE WHEN v_master.default_assignee_id IS NOT NULL THEN now() ELSE NULL END,
        auth.uid()
    )
    ON CONFLICT (master_task_id, task_date_ad) WHERE master_task_id IS NOT NULL
    DO NOTHING
    RETURNING * INTO v_row;

    IF NOT FOUND THEN
        SELECT * INTO v_row
        FROM public.daily_tasks
        WHERE master_task_id = p_master_task_id
          AND task_date_ad = p_date_ad;
        RETURN v_row;
    END IF;

    PERFORM public._log_activity(
        'task.daily_created', 'daily_task', v_row.task_code, v_row.client_id,
        format('Added one-off task %s from the Master Task catalogue', v_row.task_code)
    );
    RETURN v_row;
END;
$$;

REVOKE EXECUTE ON FUNCTION public.create_daily_task_from_master(UUID, DATE, TEXT) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.create_daily_task_from_master(UUID, DATE, TEXT) TO authenticated;
