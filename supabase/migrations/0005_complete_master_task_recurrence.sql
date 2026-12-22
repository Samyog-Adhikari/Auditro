-- Complete Master Task recurrence support and make due_rule defaults explicit.
CREATE OR REPLACE FUNCTION public.generate_daily_tasks(p_date_ad DATE, p_date_bs TEXT)
RETURNS INTEGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_rec RECORD;
    v_created INTEGER := 0;
    v_seq BIGINT;
    v_code TEXT;
    v_month_end_day INTEGER := EXTRACT(
        DAY FROM (date_trunc('month', p_date_ad) + interval '1 month - 1 day')
    )::INTEGER;
BEGIN
    IF public.current_staff_role() IS NULL
       OR public.current_staff_role() NOT IN ('admin', 'manager') THEN
        RAISE EXCEPTION 'Only admin or manager can generate daily tasks';
    END IF;

    FOR v_rec IN
        SELECT * FROM public.master_tasks
        WHERE is_active = TRUE
          AND (
              recurrence = 'daily'
              OR (
                  recurrence = 'weekly'
                  AND CASE
                          WHEN due_rule->>'iso_weekday' ~ '^[1-7]$'
                              THEN (due_rule->>'iso_weekday')::INTEGER
                          ELSE 1
                      END
                      = EXTRACT(ISODOW FROM p_date_ad)::INTEGER
              )
              OR (
                  recurrence = 'monthly'
                  AND EXTRACT(DAY FROM p_date_ad)::INTEGER
                      = LEAST(
                          CASE
                              WHEN due_rule->>'day_of_month' ~ '^([1-9]|[12][0-9]|3[01])$'
                                  THEN (due_rule->>'day_of_month')::INTEGER
                              ELSE 1
                          END,
                          v_month_end_day
                      )
              )
              OR (
                  recurrence = 'quarterly'
                  AND ((EXTRACT(MONTH FROM p_date_ad)::INTEGER - 1) % 3) + 1
                      = CASE
                            WHEN due_rule->>'month_of_quarter' ~ '^[1-3]$'
                                THEN (due_rule->>'month_of_quarter')::INTEGER
                            ELSE 1
                        END
                  AND EXTRACT(DAY FROM p_date_ad)::INTEGER
                      = LEAST(
                          CASE
                              WHEN due_rule->>'day_of_month' ~ '^([1-9]|[12][0-9]|3[01])$'
                                  THEN (due_rule->>'day_of_month')::INTEGER
                              ELSE 1
                          END,
                          v_month_end_day
                      )
              )
              OR (
                  recurrence = 'annual'
                  AND EXTRACT(MONTH FROM p_date_ad)::INTEGER
                      = CASE
                            WHEN due_rule->>'month' ~ '^([1-9]|1[0-2])$'
                                THEN (due_rule->>'month')::INTEGER
                            ELSE 1
                        END
                  AND EXTRACT(DAY FROM p_date_ad)::INTEGER
                      = LEAST(
                          CASE
                              WHEN due_rule->>'day_of_month' ~ '^([1-9]|[12][0-9]|3[01])$'
                                  THEN (due_rule->>'day_of_month')::INTEGER
                              ELSE 1
                          END,
                          v_month_end_day
                      )
              )
          )
    LOOP
        IF NOT EXISTS (
            SELECT 1 FROM public.daily_tasks
            WHERE master_task_id = v_rec.id AND task_date_ad = p_date_ad
        ) THEN
            v_seq := nextval('public.daily_task_code_seq');
            v_code := 'DT-' || replace(p_date_bs, '-', '') || '-' || lpad(v_seq::text, 4, '0');
            INSERT INTO public.daily_tasks (
                task_code, master_task_id, task_date_ad, task_date_bs,
                title, description, client_id, gate, priority,
                status, assigned_to, assigned_by, assignment_source,
                assigned_at, created_by
            ) VALUES (
                v_code, v_rec.id, p_date_ad, p_date_bs,
                v_rec.title, v_rec.description, v_rec.client_id, v_rec.gate, v_rec.priority,
                CASE WHEN v_rec.default_assignee_id IS NOT NULL THEN 'Assigned' ELSE 'Open' END,
                v_rec.default_assignee_id,
                CASE WHEN v_rec.default_assignee_id IS NOT NULL THEN auth.uid() ELSE NULL END,
                CASE WHEN v_rec.default_assignee_id IS NOT NULL THEN 'admin' ELSE 'none' END,
                CASE WHEN v_rec.default_assignee_id IS NOT NULL THEN now() ELSE NULL END,
                auth.uid()
            );
            v_created := v_created + 1;
        END IF;
    END LOOP;

    PERFORM public._log_activity(
        'task.daily_generated', 'daily_task_batch', p_date_bs, NULL,
        format('Generated %s daily tasks for %s', v_created, p_date_bs)
    );
    RETURN v_created;
END;
$$;

REVOKE EXECUTE ON FUNCTION public.generate_daily_tasks(DATE, TEXT) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.generate_daily_tasks(DATE, TEXT) TO authenticated;
