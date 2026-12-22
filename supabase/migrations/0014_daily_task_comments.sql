-- Scope task comments to assignees and managers, and make them append-only.
DROP POLICY IF EXISTS task_comments_select_authorized ON public.task_comments;
CREATE POLICY task_comments_select_authorized ON public.task_comments
    FOR SELECT TO authenticated
    USING (
        public.is_active_staff()
        AND EXISTS (
            SELECT 1
              FROM public.daily_tasks dt
             WHERE dt.id = task_comments.daily_task_id
               AND (
                   dt.assigned_to = auth.uid()
                   OR public.current_staff_role() IN ('admin', 'manager')
               )
        )
    );

REVOKE ALL ON public.task_comments FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT (id, daily_task_id, author_id, body, created_at)
    ON public.task_comments TO authenticated;

CREATE OR REPLACE FUNCTION public.add_task_comment(
    p_daily_task_id UUID,
    p_body TEXT
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_task public.daily_tasks;
    v_comment public.task_comments;
    v_author_name TEXT;
    v_body TEXT := btrim(COALESCE(p_body, ''));
    v_role TEXT;
BEGIN
    IF auth.role() <> 'authenticated' OR NOT public.is_active_staff() THEN
        RAISE EXCEPTION 'Active staff authentication is required';
    END IF;
    IF length(v_body) NOT BETWEEN 1 AND 2000 THEN
        RAISE EXCEPTION 'Task comment must contain 1 to 2000 characters';
    END IF;

    v_role := public.current_staff_role();
    SELECT * INTO v_task
      FROM public.daily_tasks dt
     WHERE dt.id = p_daily_task_id
     FOR UPDATE;
    IF v_task.id IS NULL THEN
        RAISE EXCEPTION 'Daily task not found';
    END IF;
    IF v_task.assigned_to IS DISTINCT FROM auth.uid()
       AND COALESCE(v_role, '') NOT IN ('admin', 'manager') THEN
        RAISE EXCEPTION 'Only the task assignee or a manager can comment';
    END IF;

    INSERT INTO public.task_comments (daily_task_id, author_id, body)
    VALUES (v_task.id, auth.uid(), v_body)
    RETURNING * INTO v_comment;

    SELECT p.full_name INTO v_author_name
      FROM public.profiles p
     WHERE p.id = v_comment.author_id;

    PERFORM public._log_activity(
        'task.comment_added', 'daily_task', v_task.task_code, v_task.client_id,
        'Added a comment to daily task ' || v_task.task_code
    );

    RETURN jsonb_build_object(
        'id', v_comment.id,
        'daily_task_id', v_comment.daily_task_id,
        'author_id', v_comment.author_id,
        'author_name', COALESCE(v_author_name, 'Staff member'),
        'body', v_comment.body,
        'created_at', v_comment.created_at
    );
END;
$$;

REVOKE ALL ON FUNCTION public.add_task_comment(UUID, TEXT)
    FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.add_task_comment(UUID, TEXT) TO authenticated;
