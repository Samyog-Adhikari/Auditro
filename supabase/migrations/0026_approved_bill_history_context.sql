-- Promote only released bill submissions to trusted history and expose scoped rule context.
CREATE OR REPLACE FUNCTION public.record_released_bill_history(p_ticket_id UUID)
RETURNS VOID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_ticket public.tickets%ROWTYPE;
    v_round public.rounds%ROWTYPE;
    v_data JSONB;
    v_header JSONB;
    v_line JSONB;
    v_invoice_no TEXT;
    v_date_bs TEXT;
    v_total NUMERIC(18,2);
BEGIN
    -- Serialize repeat calls so trigger retries and the initial backfill are idempotent.
    SELECT * INTO v_ticket
      FROM public.tickets
     WHERE id = p_ticket_id AND gate = 'bill' AND status = 'Released'
     FOR UPDATE;
    IF NOT FOUND THEN
        RETURN;
    END IF;
    SELECT * INTO v_round
      FROM public.rounds
     WHERE ticket_id = v_ticket.id AND round_no = v_ticket.current_round;
    IF NOT FOUND THEN
        RETURN;
    END IF;
    SELECT data INTO v_data
      FROM public.submissions
     WHERE round_id = v_round.id AND gate = 'bill'
     LIMIT 1;
    IF v_data IS NULL OR jsonb_typeof(v_data->'header') <> 'object' THEN
        RETURN;
    END IF;

    v_header := v_data->'header';
    v_invoice_no := NULLIF(btrim(v_header->>'invoice_no'), '');
    v_date_bs := NULLIF(btrim(v_header->>'invoice_date_bs'), '');
    IF v_invoice_no IS NULL OR v_date_bs IS NULL
       OR v_header->>'grand_total' IS NULL THEN
        RETURN;
    END IF;
    BEGIN
        v_total := (v_header->>'grand_total')::NUMERIC(18,2);
    EXCEPTION WHEN invalid_text_representation OR numeric_value_out_of_range THEN
        RETURN;
    END;

    IF NOT EXISTS (
        SELECT 1 FROM public.history_facts
         WHERE source_ticket_id = v_ticket.id AND fact_type = 'invoice'
           AND key = v_invoice_no
    ) THEN
        INSERT INTO public.history_facts (
            client_id, gate, fact_type, key, period_bs, date_bs, date_ad,
            amount, payload, source_ticket_id, source_drive_file_id, source_revision, trust
        ) VALUES (
            v_ticket.client_id, 'bill', 'invoice', v_invoice_no,
            split_part(v_date_bs, '-', 1), v_date_bs,
            COALESCE(v_round.checked_at, v_round.created_at)::DATE,
            v_total,
            jsonb_build_object(
                'ticket_no', v_ticket.ticket_no,
                'invoice_no', v_invoice_no,
                'date_bs', v_date_bs,
                'date_ad', COALESCE(v_round.checked_at, v_round.created_at)::DATE,
                'buyer_name', COALESCE(v_header->>'buyer_name', ''),
                'buyer_pan', v_header->>'buyer_pan',
                'grand_total', v_total,
                'lines', COALESCE(v_data->'lines', '[]'::JSONB)
            ),
            v_ticket.id,
            (SELECT d.drive_file_id FROM public.documents d WHERE d.round_id = v_round.id LIMIT 1),
            (SELECT d.drive_revision_id FROM public.documents d WHERE d.round_id = v_round.id LIMIT 1),
            'high'
        );
    END IF;

    FOR v_line IN
        SELECT value FROM jsonb_array_elements(
            CASE WHEN jsonb_typeof(v_data->'lines') = 'array'
                 THEN v_data->'lines' ELSE '[]'::JSONB END
        )
    LOOP
        IF NULLIF(btrim(v_line->>'description'), '') IS NULL
           OR v_line->>'rate' IS NULL THEN
            CONTINUE;
        END IF;
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM public.history_facts
                 WHERE source_ticket_id = v_ticket.id
                   AND fact_type = 'item_rate'
                   AND key = lower(regexp_replace(btrim(v_line->>'description'), '\s+', ' ', 'g'))
                   AND amount = (v_line->>'rate')::NUMERIC(18,2)
            ) THEN
                INSERT INTO public.history_facts (
                    client_id, gate, fact_type, key, period_bs, date_bs, date_ad,
                    amount, quantity, payload, source_ticket_id, trust
                ) VALUES (
                    v_ticket.client_id, 'bill', 'item_rate',
                    lower(regexp_replace(btrim(v_line->>'description'), '\s+', ' ', 'g')),
                    split_part(v_date_bs, '-', 1), v_date_bs,
                    COALESCE(v_round.checked_at, v_round.created_at)::DATE,
                    (v_line->>'rate')::NUMERIC(18,2),
                    NULLIF(v_line->>'quantity', '')::NUMERIC(18,4),
                    jsonb_build_object('ticket_no', v_ticket.ticket_no, 'invoice_no', v_invoice_no),
                    v_ticket.id, 'high'
                );
            END IF;
        EXCEPTION WHEN invalid_text_representation OR numeric_value_out_of_range THEN
            CONTINUE;
        END;
    END LOOP;
END;
$$;
REVOKE ALL ON FUNCTION public.record_released_bill_history(UUID)
    FROM PUBLIC, anon, authenticated;

CREATE OR REPLACE FUNCTION public.capture_released_bill_history()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
BEGIN
    IF NEW.status = 'Released' AND OLD.status IS DISTINCT FROM 'Released' THEN
        PERFORM public.record_released_bill_history(NEW.id);
    END IF;
    RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION public.capture_released_bill_history()
    FROM PUBLIC, anon, authenticated;
DROP TRIGGER IF EXISTS tr_capture_released_bill_history ON public.tickets;
CREATE TRIGGER tr_capture_released_bill_history
    AFTER UPDATE OF status ON public.tickets
    FOR EACH ROW
    EXECUTE FUNCTION public.capture_released_bill_history();

-- Backfill existing released records through the same idempotent writer.
DO $$
DECLARE
    v_ticket_id UUID;
BEGIN
    FOR v_ticket_id IN
        SELECT id FROM public.tickets WHERE gate = 'bill' AND status = 'Released'
    LOOP
        PERFORM public.record_released_bill_history(v_ticket_id);
    END LOOP;
END;
$$;

DROP POLICY IF EXISTS exceptions_read_senior_client_scope ON public.exceptions;
CREATE POLICY exceptions_read_senior_client_scope ON public.exceptions
    FOR SELECT TO authenticated
    USING (
        public.is_active_staff()
        AND public.current_staff_role() IN ('senior', 'manager', 'partner', 'admin')
        AND public.has_client_access(client_id)
    );

CREATE OR REPLACE FUNCTION public.get_bill_history_context(p_client_id UUID)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_invoice_rows JSONB;
    v_rate_rows JSONB;
    v_counterparties JSONB;
    v_waivers JSONB;
BEGIN
    IF NOT public.is_active_staff() OR NOT public.has_client_access(p_client_id) THEN
        RAISE EXCEPTION 'Access denied to approved client history';
    END IF;
    SELECT COALESCE(jsonb_agg(jsonb_build_object(
               'ticket_no', hf.payload->>'ticket_no',
               'invoice_no', hf.payload->>'invoice_no',
               'date_bs', hf.payload->>'date_bs',
               'date_ad', hf.date_ad,
               'buyer_name', COALESCE(hf.payload->>'buyer_name', ''),
               'buyer_pan', hf.payload->>'buyer_pan',
               'grand_total', hf.amount
           ) ORDER BY hf.date_ad, hf.created_at), '[]'::JSONB)
      INTO v_invoice_rows
      FROM public.history_facts hf
     WHERE hf.client_id = p_client_id
       AND hf.gate = 'bill'
       AND hf.fact_type = 'invoice'
       AND hf.trust = 'high'
       AND hf.superseded_by IS NULL;
    SELECT COALESCE(jsonb_agg(jsonb_build_object('key', hf.key, 'amount', hf.amount)), '[]'::JSONB)
      INTO v_rate_rows
      FROM public.history_facts hf
     WHERE hf.client_id = p_client_id
       AND hf.gate = 'bill'
       AND hf.fact_type = 'item_rate'
       AND hf.trust = 'high'
       AND hf.superseded_by IS NULL;
    SELECT COALESCE(jsonb_object_agg(cp.normalized_name, cp.pan), '{}'::JSONB)
      INTO v_counterparties
      FROM public.counterparties cp
     WHERE cp.client_id = p_client_id AND cp.verified = TRUE;
    SELECT COALESCE(jsonb_object_agg(e.rule_id, e.reason), '{}'::JSONB)
      INTO v_waivers
      FROM public.exceptions e
     WHERE e.client_id = p_client_id
       AND e.gate = 'bill'
       AND e.status = 'active'
       AND (e.expires_at IS NULL OR e.expires_at > now());
    RETURN jsonb_build_object(
        'invoices', v_invoice_rows,
        'item_rates', v_rate_rows,
        'known_counterparties', v_counterparties,
        'active_waivers', v_waivers
    );
END;
$$;
REVOKE ALL ON FUNCTION public.get_bill_history_context(UUID)
    FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.get_bill_history_context(UUID) TO authenticated;
