-- Preserve ticket state transitions so reports can measure completed time in state.
CREATE TABLE IF NOT EXISTS public.ticket_status_history (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    ticket_id UUID NOT NULL REFERENCES public.tickets(id) ON DELETE CASCADE,
    round_no INTEGER NOT NULL CHECK (round_no > 0),
    status TEXT NOT NULL,
    entered_at TIMESTAMPTZ NOT NULL,
    changed_by UUID REFERENCES public.profiles(id),
    event_kind TEXT NOT NULL CHECK (
        event_kind IN ('created', 'status_changed', 'round_resubmitted', 'baseline_snapshot')
    ),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_ticket_status_history_ticket_time
    ON public.ticket_status_history (ticket_id, entered_at, id);
ALTER TABLE public.ticket_status_history ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.ticket_status_history FROM PUBLIC, anon, authenticated;
GRANT SELECT ON public.ticket_status_history TO authenticated;
CREATE POLICY ticket_status_history_read_scope ON public.ticket_status_history
    FOR SELECT TO authenticated
    USING (
        public.is_active_staff()
        AND EXISTS (
            SELECT 1 FROM public.tickets t
             WHERE t.id = ticket_status_history.ticket_id
               AND (
                   t.submitter_id = auth.uid()
                   OR (
                       public.current_staff_role() <> 'junior'
                       AND public.has_client_access(t.client_id)
                   )
               )
        )
    );

-- Existing tickets have no reliable prior transition timeline; retain only a dated baseline.
INSERT INTO public.ticket_status_history (
    ticket_id, round_no, status, entered_at, event_kind
)
SELECT id, GREATEST(1, current_round), status, COALESCE(updated_at, created_at),
       'baseline_snapshot'
  FROM public.tickets;

CREATE OR REPLACE FUNCTION public.capture_ticket_status_history()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        INSERT INTO public.ticket_status_history (
            ticket_id, round_no, status, entered_at, changed_by, event_kind
        ) VALUES (
            NEW.id, GREATEST(1, NEW.current_round), NEW.status,
            COALESCE(NEW.created_at, now()), auth.uid(), 'created'
        );
    ELSIF OLD.status IS DISTINCT FROM NEW.status
       OR OLD.current_round IS DISTINCT FROM NEW.current_round THEN
        INSERT INTO public.ticket_status_history (
            ticket_id, round_no, status, entered_at, changed_by, event_kind
        ) VALUES (
            NEW.id, GREATEST(1, NEW.current_round), NEW.status, now(), auth.uid(),
            CASE WHEN OLD.current_round IS DISTINCT FROM NEW.current_round
                 THEN 'round_resubmitted' ELSE 'status_changed' END
        );
    END IF;
    RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION public.capture_ticket_status_history() FROM PUBLIC, anon, authenticated;
DROP TRIGGER IF EXISTS tr_capture_ticket_status_history ON public.tickets;
CREATE TRIGGER tr_capture_ticket_status_history
    AFTER INSERT OR UPDATE OF status, current_round ON public.tickets
    FOR EACH ROW
    EXECUTE FUNCTION public.capture_ticket_status_history();
