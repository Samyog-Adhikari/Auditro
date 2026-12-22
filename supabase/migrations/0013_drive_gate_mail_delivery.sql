-- Bind accepted Gmail messages to requests and provide an idempotent reply outbox.
ALTER TABLE public.intake_requests
    ADD COLUMN IF NOT EXISTS gmail_thread_id TEXT,
    ADD COLUMN IF NOT EXISTS gmail_message_id TEXT,
    ADD COLUMN IF NOT EXISTS reply_claim_token UUID,
    ADD COLUMN IF NOT EXISTS reply_lease_until TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS reply_attempt_count SMALLINT NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS reply_next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    ADD COLUMN IF NOT EXISTS reply_sent_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS reply_sent_message_id TEXT,
    ADD COLUMN IF NOT EXISTS reply_delivery_failed_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS reply_delivery_error_code TEXT;

CREATE INDEX IF NOT EXISTS ix_intake_requests_reply_outbox
    ON public.intake_requests (reply_next_attempt_at, created_at)
    WHERE channel = 'email' AND reply_sent_at IS NULL AND reply_text IS NOT NULL;

CREATE OR REPLACE FUNCTION public.bind_intake_mail_metadata(
    p_request_id UUID,
    p_message_id TEXT,
    p_gmail_thread_id TEXT,
    p_gmail_message_id TEXT
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_row public.intake_requests;
BEGIN
    IF auth.role() <> 'service_role' THEN
        RAISE EXCEPTION 'Mail metadata binding is server-only';
    END IF;
    IF p_gmail_thread_id IS NULL OR p_gmail_thread_id !~ '^[A-Za-z0-9_-]{1,200}$'
       OR p_gmail_message_id IS NULL OR p_gmail_message_id !~ '^[A-Za-z0-9_-]{1,200}$' THEN
        RAISE EXCEPTION 'Valid Gmail thread and message IDs are required';
    END IF;

    SELECT * INTO v_row
      FROM public.intake_requests r
     WHERE r.id = p_request_id
     FOR UPDATE;
    IF v_row.id IS NULL OR v_row.channel <> 'email'
       OR v_row.message_id IS DISTINCT FROM btrim(p_message_id) THEN
        RAISE EXCEPTION 'Gmail message does not match the email intake request';
    END IF;
    IF (v_row.gmail_thread_id IS NOT NULL AND v_row.gmail_thread_id <> p_gmail_thread_id)
       OR (v_row.gmail_message_id IS NOT NULL AND v_row.gmail_message_id <> p_gmail_message_id) THEN
        RAISE EXCEPTION 'Gmail message metadata cannot change after it is bound';
    END IF;

    UPDATE public.intake_requests
       SET gmail_thread_id = p_gmail_thread_id,
           gmail_message_id = p_gmail_message_id,
           updated_at = now()
     WHERE id = v_row.id
     RETURNING * INTO v_row;
    RETURN jsonb_build_object('id', v_row.id, 'gmail_thread_id', v_row.gmail_thread_id);
END;
$$;

CREATE OR REPLACE FUNCTION public.claim_intake_reply(
    p_worker_id TEXT,
    p_lease_seconds INTEGER DEFAULT 300
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_row public.intake_requests;
BEGIN
    IF auth.role() <> 'service_role' THEN
        RAISE EXCEPTION 'Mail reply delivery is server-only';
    END IF;
    IF p_worker_id IS NULL OR p_worker_id !~ '^[A-Za-z0-9._-]{1,64}$' THEN
        RAISE EXCEPTION 'Invalid mail reply worker identifier';
    END IF;
    IF p_lease_seconds IS NULL OR p_lease_seconds NOT BETWEEN 30 AND 900 THEN
        RAISE EXCEPTION 'Mail reply lease must be between 30 and 900 seconds';
    END IF;

    UPDATE public.intake_requests
       SET reply_delivery_failed_at = now(),
           reply_delivery_error_code = 'reply_attempts_exhausted',
           reply_claim_token = NULL,
           reply_lease_until = NULL,
           updated_at = now()
     WHERE channel = 'email'
       AND reply_text IS NOT NULL
       AND reply_sent_at IS NULL
       AND reply_delivery_failed_at IS NULL
       AND reply_attempt_count >= max_attempts
       AND (reply_lease_until IS NULL OR reply_lease_until <= now());

    SELECT * INTO v_row
      FROM public.intake_requests r
     WHERE r.channel = 'email'
       AND r.status IN ('needs_verification', 'ready_for_review', 'failed')
       AND r.reply_text IS NOT NULL
       AND r.gmail_thread_id IS NOT NULL
       AND r.gmail_message_id IS NOT NULL
       AND r.reply_sent_at IS NULL
       AND r.reply_delivery_failed_at IS NULL
       AND r.reply_attempt_count < r.max_attempts
       AND r.reply_next_attempt_at <= now()
       AND (r.reply_claim_token IS NULL OR r.reply_lease_until <= now())
     ORDER BY r.reply_next_attempt_at, r.created_at
     LIMIT 1
     FOR UPDATE SKIP LOCKED;
    IF v_row.id IS NULL THEN
        RETURN jsonb_build_object('claimed', FALSE);
    END IF;

    UPDATE public.intake_requests
       SET reply_claim_token = gen_random_uuid(),
           reply_lease_until = now() + make_interval(secs => p_lease_seconds),
           reply_attempt_count = reply_attempt_count + 1,
           updated_at = now()
     WHERE id = v_row.id
     RETURNING * INTO v_row;

    RETURN jsonb_build_object(
        'claimed', TRUE,
        'request_id', v_row.id,
        'claim_token', v_row.reply_claim_token,
        'gmail_thread_id', v_row.gmail_thread_id,
        'gmail_message_id', v_row.gmail_message_id,
        'reply_text', v_row.reply_text,
        'status', v_row.status,
        'ticket_id', v_row.ticket_id,
        'round_id', v_row.round_id
    );
END;
$$;

CREATE OR REPLACE FUNCTION public.complete_intake_reply(
    p_request_id UUID,
    p_claim_token UUID,
    p_reply_message_id TEXT
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_row public.intake_requests;
BEGIN
    IF auth.role() <> 'service_role' THEN
        RAISE EXCEPTION 'Mail reply completion is server-only';
    END IF;
    IF p_reply_message_id IS NULL OR p_reply_message_id !~ '^[A-Za-z0-9_-]{1,200}$' THEN
        RAISE EXCEPTION 'A valid Gmail reply message ID is required';
    END IF;

    SELECT * INTO v_row
      FROM public.intake_requests r
     WHERE r.id = p_request_id
     FOR UPDATE;
    IF v_row.id IS NULL OR v_row.channel <> 'email' THEN
        RAISE EXCEPTION 'Email intake request not found';
    END IF;
    IF v_row.reply_sent_at IS NOT NULL THEN
        RETURN jsonb_build_object(
            'sent', TRUE,
            'reply_message_id', v_row.reply_sent_message_id,
            'replayed', TRUE
        );
    END IF;
    IF v_row.reply_claim_token IS DISTINCT FROM p_claim_token
       OR v_row.reply_lease_until IS NULL
       OR v_row.reply_lease_until <= now() THEN
        RAISE EXCEPTION 'Mail reply claim is missing or expired';
    END IF;

    UPDATE public.intake_requests
       SET reply_sent_at = now(),
           reply_sent_message_id = p_reply_message_id,
           reply_claim_token = NULL,
           reply_lease_until = NULL,
           reply_delivery_error_code = NULL,
           updated_at = now()
     WHERE id = v_row.id
     RETURNING * INTO v_row;
    PERFORM public._log_activity(
        'intake.reply_sent', 'intake_request', v_row.id::TEXT, v_row.client_id,
        'Drive gate result delivered in the original Gmail thread'
    );
    RETURN jsonb_build_object(
        'sent', TRUE,
        'reply_message_id', v_row.reply_sent_message_id,
        'replayed', FALSE
    );
END;
$$;

REVOKE ALL ON FUNCTION public.bind_intake_mail_metadata(UUID, TEXT, TEXT, TEXT)
    FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.bind_intake_mail_metadata(UUID, TEXT, TEXT, TEXT)
    TO service_role;
REVOKE ALL ON FUNCTION public.claim_intake_reply(TEXT, INTEGER)
    FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.claim_intake_reply(TEXT, INTEGER) TO service_role;
REVOKE ALL ON FUNCTION public.complete_intake_reply(UUID, UUID, TEXT)
    FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.complete_intake_reply(UUID, UUID, TEXT)
    TO service_role;
