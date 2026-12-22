-- Store task timer sessions as server timestamped, append-mostly rows.
CREATE TABLE IF NOT EXISTS public.task_time_entries (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    daily_task_id UUID NOT NULL REFERENCES public.daily_tasks(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES public.profiles(id),
    status TEXT NOT NULL CHECK (status IN ('running', 'paused', 'stopped')),
    started_at TIMESTAMPTZ,
    stopped_at TIMESTAMPTZ,
    elapsed_seconds INTEGER NOT NULL DEFAULT 0 CHECK (elapsed_seconds >= 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_task_time_entries_one_active_per_user
    ON public.task_time_entries(user_id)
    WHERE status IN ('running', 'paused');
CREATE INDEX IF NOT EXISTS ix_task_time_entries_task
    ON public.task_time_entries(daily_task_id, user_id, created_at);
ALTER TABLE public.task_time_entries ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS task_time_entries_select ON public.task_time_entries;
CREATE POLICY task_time_entries_select ON public.task_time_entries
    FOR SELECT USING (
        public.is_active_staff()
        AND (
            user_id = auth.uid()
            OR public.current_staff_role() IN ('admin', 'manager', 'partner')
        )
    );
DROP POLICY IF EXISTS task_time_entries_no_direct_write ON public.task_time_entries;
CREATE POLICY task_time_entries_no_direct_write ON public.task_time_entries
    FOR ALL USING (FALSE) WITH CHECK (FALSE);

CREATE OR REPLACE FUNCTION public.start_daily_task_timer(p_daily_task_id UUID)
RETURNS public.task_time_entries
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_task public.daily_tasks;
    v_entry public.task_time_entries;
BEGIN
    IF NOT public.is_active_staff() THEN
        RAISE EXCEPTION 'Active staff required';
    END IF;
    SELECT * INTO v_task FROM public.daily_tasks WHERE id = p_daily_task_id FOR UPDATE;
    IF v_task.id IS NULL OR v_task.assigned_to IS DISTINCT FROM auth.uid()
       OR v_task.status NOT IN ('Assigned', 'Claimed', 'InProgress') THEN
        RAISE EXCEPTION 'Task must be assigned to the current user and active';
    END IF;
    IF EXISTS (
        SELECT 1 FROM public.task_time_entries
         WHERE user_id = auth.uid() AND status IN ('running', 'paused')
    ) THEN
        RAISE EXCEPTION 'A task timer is already active';
    END IF;
    INSERT INTO public.task_time_entries (
        daily_task_id, user_id, status, started_at
    ) VALUES (p_daily_task_id, auth.uid(), 'running', now())
    RETURNING * INTO v_entry;
    PERFORM public._log_activity(
        'daily_task.timer_started', 'daily_task', p_daily_task_id::TEXT,
        v_task.client_id, 'Started a Daily Task timer'
    );
    RETURN v_entry;
END;
$$;

CREATE OR REPLACE FUNCTION public.pause_daily_task_timer(p_entry_id UUID)
RETURNS public.task_time_entries
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_entry public.task_time_entries;
    v_task public.daily_tasks;
BEGIN
    IF NOT public.is_active_staff() THEN RAISE EXCEPTION 'Active staff required'; END IF;
    SELECT * INTO v_entry FROM public.task_time_entries WHERE id = p_entry_id FOR UPDATE;
    IF v_entry.id IS NULL OR v_entry.user_id IS DISTINCT FROM auth.uid()
       OR v_entry.status <> 'running' THEN
        RAISE EXCEPTION 'Only your running task timer can be paused';
    END IF;
    SELECT * INTO v_task FROM public.daily_tasks WHERE id = v_entry.daily_task_id FOR UPDATE;
    UPDATE public.task_time_entries
       SET elapsed_seconds = elapsed_seconds + GREATEST(0, floor(extract(epoch FROM (now() - started_at)))::INTEGER),
           started_at = NULL, status = 'paused', updated_at = now()
     WHERE id = v_entry.id RETURNING * INTO v_entry;
    PERFORM public._log_activity(
        'daily_task.timer_paused', 'daily_task', v_task.id::TEXT,
        v_task.client_id, 'Paused a Daily Task timer'
    );
    RETURN v_entry;
END;
$$;

CREATE OR REPLACE FUNCTION public.resume_daily_task_timer(p_entry_id UUID)
RETURNS public.task_time_entries
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_entry public.task_time_entries;
    v_task public.daily_tasks;
BEGIN
    IF NOT public.is_active_staff() THEN RAISE EXCEPTION 'Active staff required'; END IF;
    SELECT * INTO v_entry FROM public.task_time_entries WHERE id = p_entry_id FOR UPDATE;
    IF v_entry.id IS NULL OR v_entry.user_id IS DISTINCT FROM auth.uid()
       OR v_entry.status <> 'paused' THEN
        RAISE EXCEPTION 'Only your paused task timer can be resumed';
    END IF;
    SELECT * INTO v_task FROM public.daily_tasks WHERE id = v_entry.daily_task_id FOR UPDATE;
    IF v_task.assigned_to IS DISTINCT FROM auth.uid()
       OR v_task.status NOT IN ('Assigned', 'Claimed', 'InProgress') THEN
        RAISE EXCEPTION 'Task is no longer assigned and active';
    END IF;
    UPDATE public.task_time_entries
       SET started_at = now(), status = 'running', updated_at = now()
     WHERE id = v_entry.id RETURNING * INTO v_entry;
    PERFORM public._log_activity(
        'daily_task.timer_resumed', 'daily_task', v_task.id::TEXT,
        v_task.client_id, 'Resumed a Daily Task timer'
    );
    RETURN v_entry;
END;
$$;

CREATE OR REPLACE FUNCTION public.stop_daily_task_timer(p_entry_id UUID)
RETURNS public.task_time_entries
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_entry public.task_time_entries;
    v_task public.daily_tasks;
BEGIN
    IF NOT public.is_active_staff() THEN RAISE EXCEPTION 'Active staff required'; END IF;
    SELECT * INTO v_entry FROM public.task_time_entries WHERE id = p_entry_id FOR UPDATE;
    IF v_entry.id IS NULL OR v_entry.user_id IS DISTINCT FROM auth.uid()
       OR v_entry.status NOT IN ('running', 'paused') THEN
        RAISE EXCEPTION 'Only your active task timer can be stopped';
    END IF;
    SELECT * INTO v_task FROM public.daily_tasks WHERE id = v_entry.daily_task_id FOR UPDATE;
    UPDATE public.task_time_entries
       SET elapsed_seconds = elapsed_seconds + CASE
               WHEN status = 'running'
               THEN GREATEST(0, floor(extract(epoch FROM (now() - started_at)))::INTEGER)
               ELSE 0 END,
           started_at = NULL, stopped_at = now(), status = 'stopped', updated_at = now()
     WHERE id = v_entry.id RETURNING * INTO v_entry;
    PERFORM public._log_activity(
        'daily_task.timer_stopped', 'daily_task', v_task.id::TEXT,
        v_task.client_id, 'Stopped a Daily Task timer'
    );
    RETURN v_entry;
END;
$$;

REVOKE ALL ON FUNCTION public.start_daily_task_timer(UUID) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.start_daily_task_timer(UUID) TO authenticated;
REVOKE ALL ON FUNCTION public.pause_daily_task_timer(UUID) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.pause_daily_task_timer(UUID) TO authenticated;
REVOKE ALL ON FUNCTION public.resume_daily_task_timer(UUID) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.resume_daily_task_timer(UUID) TO authenticated;
REVOKE ALL ON FUNCTION public.stop_daily_task_timer(UUID) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.stop_daily_task_timer(UUID) TO authenticated;
