-- Keep ticket approval requirements on the server and enforce each round's ordered path.
CREATE TABLE IF NOT EXISTS public.approval_matrix_versions (
    version TEXT PRIMARY KEY,
    config JSONB NOT NULL,
    active BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_approval_matrix_one_active
    ON public.approval_matrix_versions (active) WHERE active;
ALTER TABLE public.approval_matrix_versions ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.approval_matrix_versions FROM PUBLIC, anon, authenticated;

INSERT INTO public.approval_matrix_versions (version, config, active)
VALUES (
    '1.0.0',
    '{
      "default": {"steps": [{"role": "senior"}]},
      "gates": {
        "bill": {
          "steps": [{"role": "senior"}],
          "escalate": [{
            "when": {"any": [
              {"ref": "header.grand_total", "gt": 500000},
              {"ref": "client.risk_level", "equals": "high"}
            ]},
            "add_steps": [{"role": "partner"}]
          }]
        },
        "vat": {"steps": [{"role": "senior"}, {"role": "manager"}]},
        "itr": {"steps": [{"role": "senior"}, {"role": "partner"}]}
      },
      "rules": {
        "submitter_cannot_approve": true,
        "same_person_cannot_approve_twice": true,
        "sla_hours": {"senior": 24, "manager": 24, "partner": 48}
      }
    }'::JSONB,
    TRUE
)
ON CONFLICT (version) DO UPDATE
SET config = EXCLUDED.config, active = TRUE;

CREATE TABLE IF NOT EXISTS public.ticket_approval_steps (
    ticket_id UUID NOT NULL REFERENCES public.tickets(id) ON DELETE CASCADE,
    round_no INTEGER NOT NULL CHECK (round_no > 0),
    step_no INTEGER NOT NULL CHECK (step_no > 0),
    required_role TEXT NOT NULL CHECK (required_role IN ('senior', 'manager', 'partner')),
    matrix_version TEXT NOT NULL REFERENCES public.approval_matrix_versions(version),
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved')),
    approved_by UUID REFERENCES public.profiles(id),
    approved_at TIMESTAMPTZ,
    comment TEXT,
    PRIMARY KEY (ticket_id, round_no, step_no),
    CHECK (
        (status = 'pending' AND approved_by IS NULL AND approved_at IS NULL)
        OR (status = 'approved' AND approved_by IS NOT NULL AND approved_at IS NOT NULL)
    )
);
ALTER TABLE public.ticket_approval_steps ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.ticket_approval_steps FROM PUBLIC, anon, authenticated;
GRANT SELECT ON public.ticket_approval_steps TO authenticated;
CREATE POLICY ticket_approval_steps_read_scope ON public.ticket_approval_steps
    FOR SELECT TO authenticated
    USING (
        public.is_active_staff()
        AND EXISTS (
            SELECT 1 FROM public.tickets t
             WHERE t.id = ticket_approval_steps.ticket_id
               AND (
                   t.submitter_id = auth.uid()
                   OR (
                       public.current_staff_role() <> 'junior'
                       AND public.has_client_access(t.client_id)
                   )
               )
        )
    );

-- Older approvals used step_no to hold the ticket round. Preserve that meaning as round_no.
ALTER TABLE public.approvals ADD COLUMN IF NOT EXISTS round_no INTEGER;
UPDATE public.approvals
   SET round_no = step_no,
       step_no = 1
 WHERE round_no IS NULL;
ALTER TABLE public.approvals ALTER COLUMN round_no SET NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS ux_approvals_ticket_round_step
    ON public.approvals (ticket_id, round_no, step_no);
CREATE UNIQUE INDEX IF NOT EXISTS ux_approvals_ticket_round_actor
    ON public.approvals (ticket_id, round_no, approver_id);

CREATE OR REPLACE FUNCTION public._ensure_ticket_approval_plan(
    p_ticket_id UUID,
    p_round_no INTEGER
)
RETURNS VOID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_ticket public.tickets;
    v_risk TEXT;
    v_data JSONB := '{}'::JSONB;
    v_amount_text TEXT := '0';
    v_amount NUMERIC := 0;
    v_config JSONB;
    v_version TEXT;
    v_gate_config JSONB;
    v_steps JSONB;
    v_escalations JSONB;
    v_escalation JSONB;
    v_condition JSONB;
    v_add_steps JSONB;
    v_item JSONB;
    v_role TEXT;
    v_roles TEXT[] := ARRAY[]::TEXT[];
    v_triggered BOOLEAN;
    v_step_no INTEGER := 0;
BEGIN
    IF EXISTS (
        SELECT 1 FROM public.ticket_approval_steps
         WHERE ticket_id = p_ticket_id AND round_no = p_round_no
    ) THEN
        RETURN;
    END IF;

    SELECT t, c.risk_level
      INTO v_ticket, v_risk
      FROM public.tickets t
      JOIN public.clients c ON c.id = t.client_id
     WHERE t.id = p_ticket_id AND t.current_round = p_round_no
       AND t.status = 'ReadyForApproval';
    IF NOT FOUND THEN
        RETURN;
    END IF;

    SELECT COALESCE(s.data, '{}'::JSONB)
      INTO v_data
      FROM public.rounds r
      LEFT JOIN public.submissions s ON s.round_id = r.id
     WHERE r.ticket_id = p_ticket_id AND r.round_no = p_round_no
     ORDER BY s.created_at DESC NULLS LAST
     LIMIT 1;
    v_amount_text := COALESCE(
        v_data #>> '{header,grand_total}',
        v_data #>> '{grand_total}',
        '0'
    );
    IF v_amount_text ~ '^-?[0-9]+([.][0-9]+)?$' THEN
        v_amount := v_amount_text::NUMERIC;
    END IF;

    SELECT version, config
      INTO v_version, v_config
      FROM public.approval_matrix_versions
     WHERE active
     ORDER BY created_at DESC
     LIMIT 1;
    IF v_config IS NULL THEN
        RAISE EXCEPTION 'No active approval matrix is configured';
    END IF;

    v_gate_config := COALESCE(
        v_config->'gates'->v_ticket.gate,
        v_config->'default',
        '{"steps":[{"role":"senior"}]}'::JSONB
    );
    v_steps := COALESCE(v_gate_config->'steps', '[]'::JSONB);
    FOR v_item IN SELECT value FROM jsonb_array_elements(v_steps)
    LOOP
        v_role := v_item->>'role';
        IF v_role IS NOT NULL AND NOT (v_role = ANY(v_roles)) THEN
            v_roles := array_append(v_roles, v_role);
        END IF;
    END LOOP;

    v_escalations := COALESCE(v_gate_config->'escalate', '[]'::JSONB);
    FOR v_escalation IN SELECT value FROM jsonb_array_elements(v_escalations)
    LOOP
        v_triggered := FALSE;
        FOR v_condition IN
            SELECT value
              FROM jsonb_array_elements(
                  COALESCE(v_escalation->'when'->'any', '[]'::JSONB)
              )
        LOOP
            IF v_condition->>'ref' = 'header.grand_total'
               AND v_condition ? 'gt'
               AND v_amount > (v_condition->>'gt')::NUMERIC THEN
                v_triggered := TRUE;
            ELSIF v_condition->>'ref' = 'client.risk_level'
               AND v_condition->>'equals' = v_risk THEN
                v_triggered := TRUE;
            END IF;
        END LOOP;
        IF v_triggered THEN
            v_add_steps := COALESCE(v_escalation->'add_steps', '[]'::JSONB);
            FOR v_item IN SELECT value FROM jsonb_array_elements(v_add_steps)
            LOOP
                v_role := v_item->>'role';
                IF v_role IS NOT NULL AND NOT (v_role = ANY(v_roles)) THEN
                    v_roles := array_append(v_roles, v_role);
                END IF;
            END LOOP;
        END IF;
    END LOOP;

    IF cardinality(v_roles) = 0 THEN
        v_roles := ARRAY['senior'];
    END IF;
    FOREACH v_role IN ARRAY v_roles
    LOOP
        v_step_no := v_step_no + 1;
        INSERT INTO public.ticket_approval_steps (
            ticket_id, round_no, step_no, required_role, matrix_version
        ) VALUES (p_ticket_id, p_round_no, v_step_no, v_role, v_version);
    END LOOP;
END;
$$;
REVOKE ALL ON FUNCTION public._ensure_ticket_approval_plan(UUID, INTEGER)
    FROM PUBLIC, anon, authenticated;

CREATE OR REPLACE FUNCTION public.ensure_ticket_approval_plan_after_ticket_change()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
BEGIN
    IF NEW.status = 'ReadyForApproval' THEN
        PERFORM public._ensure_ticket_approval_plan(NEW.id, NEW.current_round);
    END IF;
    RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION public.ensure_ticket_approval_plan_after_ticket_change()
    FROM PUBLIC, anon, authenticated;
DROP TRIGGER IF EXISTS tr_ticket_approval_plan_after_change ON public.tickets;
CREATE CONSTRAINT TRIGGER tr_ticket_approval_plan_after_change
    AFTER INSERT OR UPDATE OF status, current_round ON public.tickets
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW
    EXECUTE FUNCTION public.ensure_ticket_approval_plan_after_ticket_change();

DO $$
DECLARE
    v_ticket RECORD;
BEGIN
    FOR v_ticket IN
        SELECT id, current_round
          FROM public.tickets
         WHERE status = 'ReadyForApproval'
    LOOP
        PERFORM public._ensure_ticket_approval_plan(v_ticket.id, v_ticket.current_round);
    END LOOP;
END;
$$;

CREATE OR REPLACE FUNCTION public.approve_ticket(
    p_ticket_id UUID,
    p_comment TEXT DEFAULT ''
)
RETURNS public.tickets
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_ticket public.tickets;
    v_step public.ticket_approval_steps;
    v_role TEXT := public.current_staff_role();
    v_pending INTEGER;
    v_total INTEGER;
BEGIN
    IF NOT public.is_active_staff() THEN
        RAISE EXCEPTION 'Only active staff can approve tickets';
    END IF;
    SELECT * INTO v_ticket
      FROM public.tickets
     WHERE id = p_ticket_id
     FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Ticket not found';
    END IF;
    IF v_ticket.status <> 'ReadyForApproval' THEN
        RAISE EXCEPTION 'Only ReadyForApproval tickets can be approved';
    END IF;
    IF v_ticket.submitter_id = auth.uid() THEN
        RAISE EXCEPTION 'Submitter cannot approve their own ticket';
    END IF;
    IF NOT public.has_client_access(v_ticket.client_id) THEN
        RAISE EXCEPTION 'Approver lacks access to this client';
    END IF;

    PERFORM public._ensure_ticket_approval_plan(p_ticket_id, v_ticket.current_round);
    SELECT * INTO v_step
      FROM public.ticket_approval_steps
     WHERE ticket_id = p_ticket_id
       AND round_no = v_ticket.current_round
       AND status = 'pending'
     ORDER BY step_no
     LIMIT 1
     FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'No pending approval step exists for this ticket round';
    END IF;
    IF v_role IS DISTINCT FROM v_step.required_role THEN
        RAISE EXCEPTION 'The next approval step requires the % role', v_step.required_role;
    END IF;
    IF EXISTS (
        SELECT 1 FROM public.ticket_approval_steps
         WHERE ticket_id = p_ticket_id
           AND round_no = v_ticket.current_round
           AND approved_by = auth.uid()
    ) THEN
        RAISE EXCEPTION 'One person cannot approve more than one step';
    END IF;

    UPDATE public.ticket_approval_steps
       SET status = 'approved',
           approved_by = auth.uid(),
           approved_at = now(),
           comment = NULLIF(btrim(COALESCE(p_comment, '')), '')
     WHERE ticket_id = p_ticket_id
       AND round_no = v_ticket.current_round
       AND step_no = v_step.step_no;
    INSERT INTO public.approvals (
        ticket_id, round_no, step_no, required_role, approver_id, decision, comment
    ) VALUES (
        p_ticket_id, v_ticket.current_round, v_step.step_no, v_step.required_role,
        auth.uid(), 'approved', NULLIF(btrim(COALESCE(p_comment, '')), '')
    );

    SELECT count(*) FILTER (WHERE status = 'pending'), count(*)
      INTO v_pending, v_total
      FROM public.ticket_approval_steps
     WHERE ticket_id = p_ticket_id AND round_no = v_ticket.current_round;
    IF v_pending = 0 THEN
        UPDATE public.tickets
           SET status = 'Approved', updated_at = now()
         WHERE id = p_ticket_id
         RETURNING * INTO v_ticket;
    ELSE
        SELECT * INTO v_ticket FROM public.tickets WHERE id = p_ticket_id;
    END IF;

    PERFORM public._log_activity(
        'ticket.approval_step_approved', 'ticket', v_ticket.ticket_no, v_ticket.client_id,
        format('Approved step %s of %s for %s', v_step.step_no, v_total, v_ticket.ticket_no)
    );
    RETURN v_ticket;
END;
$$;
REVOKE ALL ON FUNCTION public.approve_ticket(UUID, TEXT) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.approve_ticket(UUID, TEXT) TO authenticated;
