-- Idempotent app/email intake records and server-only worker lease RPCs.
-- Apply after 0009_client_catalog_activity.sql.

CREATE TABLE IF NOT EXISTS public.intake_requests (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    channel TEXT NOT NULL CHECK (channel IN ('app', 'email')),
    request_key TEXT NOT NULL UNIQUE
        CHECK (length(request_key) BETWEEN 8 AND 255 AND request_key = btrim(request_key)),
    message_id TEXT,
    actor_id UUID REFERENCES public.profiles(id),
    sender_email TEXT,
    client_id UUID REFERENCES public.clients(id),
    client_code TEXT NOT NULL
        CHECK (client_code = upper(btrim(client_code)) AND client_code ~ '^[A-Z0-9][A-Z0-9_-]{0,31}$'),
    gate TEXT NOT NULL
        CHECK (gate IN ('bill', 'vat', 'tds', 'ledger', 'bank', 'payroll', 'itr', 'mail')),
    drive_file_id TEXT NOT NULL
        CHECK (drive_file_id ~ '^[A-Za-z0-9_-]{1,200}$'),
    file_revision_id TEXT,
    file_md5 TEXT,
    file_modified_at TIMESTAMPTZ,
    file_name TEXT,
    file_mime_type TEXT,
    file_size_bytes BIGINT CHECK (file_size_bytes IS NULL OR file_size_bytes BETWEEN 0 AND 104857600),
    file_sha256 TEXT CHECK (file_sha256 IS NULL OR file_sha256 ~ '^[a-f0-9]{64}$'),
    status TEXT NOT NULL DEFAULT 'queued'
        CHECK (status IN ('queued', 'processing', 'needs_verification', 'ready_for_review', 'failed')),
    claim_token UUID,
    claimed_by TEXT,
    lease_until TIMESTAMPTZ,
    attempt_count SMALLINT NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    max_attempts SMALLINT NOT NULL DEFAULT 5 CHECK (max_attempts BETWEEN 1 AND 10),
    safe_error_code TEXT
        CHECK (safe_error_code IS NULL OR safe_error_code ~ '^[a-z][a-z0-9_]{1,63}$'),
    reply_text TEXT CHECK (reply_text IS NULL OR length(reply_text) <= 4000),
    ticket_id UUID REFERENCES public.tickets(id),
    round_id UUID REFERENCES public.rounds(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    completed_at TIMESTAMPTZ,
    CONSTRAINT intake_requests_channel_identity CHECK (
        (channel = 'app' AND actor_id IS NOT NULL AND message_id IS NULL AND sender_email IS NULL)
        OR
        (channel = 'email' AND message_id IS NOT NULL AND sender_email IS NOT NULL)
    ),
    CONSTRAINT intake_requests_email_message_shape CHECK (
        message_id IS NULL OR (length(message_id) BETWEEN 1 AND 998 AND message_id !~ '[[:cntrl:]]')
    ),
    CONSTRAINT intake_requests_email_sender_shape CHECK (
        sender_email IS NULL OR (
            length(sender_email) BETWEEN 3 AND 320
            AND sender_email = lower(btrim(sender_email))
            AND sender_email ~ '^[^[:space:]@]+@[^[:space:]@]+$'
        )
    ),
    CONSTRAINT intake_requests_status_shape CHECK (
        (status = 'processing' AND claim_token IS NOT NULL AND lease_until IS NOT NULL)
        OR (status <> 'processing' AND lease_until IS NULL)
    ),
    CONSTRAINT intake_requests_round_matches_ticket CHECK (
        (ticket_id IS NULL AND round_id IS NULL)
        OR (ticket_id IS NOT NULL AND round_id IS NOT NULL)
    )
);

CREATE UNIQUE INDEX IF NOT EXISTS ux_intake_requests_email_message_id
    ON public.intake_requests (message_id)
    WHERE message_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_intake_requests_worker_queue
    ON public.intake_requests (created_at)
    WHERE status IN ('queued', 'processing');
CREATE INDEX IF NOT EXISTS ix_intake_requests_actor_created
    ON public.intake_requests (actor_id, created_at DESC);

ALTER TABLE public.intake_requests ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS intake_requests_select_own ON public.intake_requests;
CREATE POLICY intake_requests_select_own ON public.intake_requests
    FOR SELECT TO authenticated
    USING (
        public.is_active_staff()
        AND actor_id = auth.uid()
        AND (client_id IS NULL OR public.has_client_access(client_id))
    );

-- Staff may read only their own authorized requests. All writes go through RPCs.
REVOKE ALL ON public.intake_requests FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT (
    id, channel, request_key, message_id, actor_id, sender_email, client_id, client_code,
    gate, drive_file_id, file_revision_id, file_md5, file_modified_at, file_name,
    file_mime_type, file_size_bytes, file_sha256, status, attempt_count, max_attempts,
    safe_error_code, reply_text, ticket_id, round_id, created_at, updated_at, completed_at
) ON public.intake_requests TO authenticated;

CREATE OR REPLACE FUNCTION public.create_intake_request(
    p_channel TEXT,
    p_request_key TEXT,
    p_message_id TEXT,
    p_sender_email TEXT,
    p_client_id UUID,
    p_client_code TEXT,
    p_gate TEXT,
    p_drive_file_id TEXT
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_row public.intake_requests;
    v_request_key TEXT := btrim(COALESCE(p_request_key, ''));
    v_client_code TEXT := upper(btrim(COALESCE(p_client_code, '')));
    v_gate TEXT := lower(btrim(COALESCE(p_gate, '')));
    v_drive_file_id TEXT := btrim(COALESCE(p_drive_file_id, ''));
    v_sender_email TEXT := lower(btrim(COALESCE(p_sender_email, '')));
BEGIN
    IF p_channel NOT IN ('app', 'email') THEN
        RAISE EXCEPTION 'Unsupported intake channel';
    END IF;
    IF length(v_request_key) NOT BETWEEN 8 AND 255 OR v_request_key ~ '[[:cntrl:]]' THEN
        RAISE EXCEPTION 'Invalid intake request key';
    END IF;
    IF v_client_code !~ '^[A-Z0-9][A-Z0-9_-]{0,31}$' THEN
        RAISE EXCEPTION 'Invalid client code';
    END IF;
    IF v_gate NOT IN ('bill', 'vat', 'tds', 'ledger', 'bank', 'payroll', 'itr', 'mail') THEN
        RAISE EXCEPTION 'Unsupported gate';
    END IF;
    IF v_drive_file_id !~ '^[A-Za-z0-9_-]{1,200}$' THEN
        RAISE EXCEPTION 'Invalid Drive file ID';
    END IF;

    IF p_channel = 'app' THEN
        IF auth.role() <> 'authenticated' OR NOT public.is_active_staff() THEN
            RAISE EXCEPTION 'Active staff authentication is required';
        END IF;
        IF p_client_id IS NULL OR NOT public.has_client_access(p_client_id) THEN
            RAISE EXCEPTION 'Access denied for the selected client';
        END IF;
        IF NOT EXISTS (
            SELECT 1 FROM public.clients c
             WHERE c.id = p_client_id AND c.is_active AND upper(c.code) = v_client_code
        ) THEN
            RAISE EXCEPTION 'Selected client does not match the client code';
        END IF;
        IF p_message_id IS NOT NULL OR p_sender_email IS NOT NULL THEN
            RAISE EXCEPTION 'App requests cannot contain email identity';
        END IF;
    ELSE
        IF auth.role() <> 'service_role' THEN
            RAISE EXCEPTION 'Email intake requires the automation service';
        END IF;
        IF p_message_id IS NULL OR length(btrim(p_message_id)) NOT BETWEEN 1 AND 998
           OR btrim(p_message_id) ~ '[[:cntrl:]]' THEN
            RAISE EXCEPTION 'Email message ID is required';
        END IF;
        IF length(v_sender_email) NOT BETWEEN 3 AND 320
           OR v_sender_email !~ '^[^[:space:]@]+@[^[:space:]@]+$' THEN
            RAISE EXCEPTION 'Email sender address is required';
        END IF;
    END IF;

    INSERT INTO public.intake_requests (
        channel, request_key, message_id, actor_id, sender_email,
        client_id, client_code, gate, drive_file_id
    ) VALUES (
        p_channel,
        v_request_key,
        CASE WHEN p_channel = 'email' THEN btrim(p_message_id) ELSE NULL END,
        CASE WHEN p_channel = 'app' THEN auth.uid() ELSE NULL END,
        CASE WHEN p_channel = 'email' THEN v_sender_email ELSE NULL END,
        CASE WHEN p_channel = 'app' THEN p_client_id ELSE NULL END,
        v_client_code,
        v_gate,
        v_drive_file_id
    )
    ON CONFLICT DO NOTHING
    RETURNING * INTO v_row;

    IF v_row.id IS NULL THEN
        SELECT * INTO v_row
          FROM public.intake_requests r
         WHERE r.request_key = v_request_key
            OR (p_channel = 'email' AND r.message_id = btrim(p_message_id))
         ORDER BY r.created_at
         LIMIT 1;
        IF v_row.id IS NULL THEN
            RAISE EXCEPTION 'Intake idempotency conflict';
        END IF;
        IF v_row.channel <> p_channel
           OR v_row.client_code <> v_client_code
           OR v_row.gate <> v_gate
           OR v_row.drive_file_id <> v_drive_file_id
           OR (p_channel = 'app' AND (v_row.actor_id <> auth.uid() OR v_row.client_id <> p_client_id))
           OR (p_channel = 'email' AND (
                v_row.message_id <> btrim(p_message_id) OR v_row.sender_email <> v_sender_email
           )) THEN
            RAISE EXCEPTION 'Intake idempotency key conflicts with an existing request';
        END IF;
        RETURN to_jsonb(v_row) - ARRAY['claim_token', 'claimed_by', 'lease_until'];
    END IF;

    PERFORM public._log_activity(
        'intake.created', 'intake_request', v_row.id::TEXT, v_row.client_id,
        'Drive gate request queued'
    );
    RETURN to_jsonb(v_row) - ARRAY['claim_token', 'claimed_by', 'lease_until'];
END;
$$;

CREATE OR REPLACE FUNCTION public.claim_intake_request(
    p_worker_id TEXT,
    p_lease_seconds INTEGER DEFAULT 300,
    p_request_id UUID DEFAULT NULL
)
RETURNS public.intake_requests
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_row public.intake_requests;
BEGIN
    IF auth.role() <> 'service_role' THEN
        RAISE EXCEPTION 'Only the automation worker can claim intake requests';
    END IF;
    IF p_worker_id IS NULL OR p_worker_id !~ '^[A-Za-z0-9._-]{1,64}$' THEN
        RAISE EXCEPTION 'Invalid worker identifier';
    END IF;
    IF p_lease_seconds NOT BETWEEN 30 AND 900 THEN
        RAISE EXCEPTION 'Worker lease must be between 30 and 900 seconds';
    END IF;

    FOR v_row IN
        UPDATE public.intake_requests
           SET status = 'failed',
               claim_token = NULL,
               lease_until = NULL,
               safe_error_code = 'processing_attempts_exhausted',
               reply_text = 'We could not process this request automatically. Please contact the firm.',
               completed_at = now(),
               updated_at = now()
         WHERE status = 'processing'
           AND lease_until <= now()
           AND attempt_count >= max_attempts
         RETURNING *
    LOOP
        PERFORM public._log_activity(
            'intake.failed', 'intake_request', v_row.id::TEXT, v_row.client_id,
            'Drive gate request reached its processing limit'
        );
    END LOOP;

    SELECT * INTO v_row
      FROM public.intake_requests r
     WHERE r.attempt_count < r.max_attempts
       AND (p_request_id IS NULL OR r.id = p_request_id)
       AND (r.status = 'queued' OR (r.status = 'processing' AND r.lease_until <= now()))
     ORDER BY r.created_at
     LIMIT 1
     FOR UPDATE SKIP LOCKED;

    IF v_row.id IS NULL THEN
        RETURN NULL;
    END IF;

    UPDATE public.intake_requests
       SET status = 'processing',
           claim_token = gen_random_uuid(),
           claimed_by = p_worker_id,
           lease_until = now() + make_interval(secs => p_lease_seconds),
           attempt_count = attempt_count + 1,
           safe_error_code = NULL,
           updated_at = now()
     WHERE id = v_row.id
     RETURNING * INTO v_row;

    PERFORM public._log_activity(
        'intake.claimed', 'intake_request', v_row.id::TEXT, v_row.client_id,
        'Drive gate request claimed by worker'
    );
    RETURN v_row;
END;
$$;

CREATE OR REPLACE FUNCTION public.complete_intake_request(
    p_request_id UUID,
    p_claim_token UUID,
    p_status TEXT,
    p_safe_error_code TEXT DEFAULT NULL,
    p_reply_text TEXT DEFAULT NULL,
    p_ticket_id UUID DEFAULT NULL,
    p_round_id UUID DEFAULT NULL,
    p_resolved_client_id UUID DEFAULT NULL,
    p_file_metadata JSONB DEFAULT '{}'::jsonb
)
RETURNS public.intake_requests
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_row public.intake_requests;
    v_client_code TEXT;
    v_round_ticket_id UUID;
    v_key TEXT;
BEGIN
    IF auth.role() <> 'service_role' THEN
        RAISE EXCEPTION 'Only the automation worker can complete intake requests';
    END IF;
    IF p_status NOT IN ('needs_verification', 'ready_for_review', 'failed') THEN
        RAISE EXCEPTION 'Unsupported intake result status';
    END IF;
    IF p_reply_text IS NOT NULL AND length(p_reply_text) > 4000 THEN
        RAISE EXCEPTION 'Reply text is too long';
    END IF;
    IF p_safe_error_code IS NOT NULL
       AND p_safe_error_code !~ '^[a-z][a-z0-9_]{1,63}$' THEN
        RAISE EXCEPTION 'Invalid safe error code';
    END IF;
    IF p_status = 'failed' AND p_safe_error_code IS NULL THEN
        RAISE EXCEPTION 'Failed intake requests require a safe error code';
    END IF;
    IF p_status IN ('needs_verification', 'ready_for_review')
       AND (p_ticket_id IS NULL OR p_round_id IS NULL) THEN
        RAISE EXCEPTION 'Ticket and round references are required for checked requests';
    END IF;
    IF (p_ticket_id IS NULL) <> (p_round_id IS NULL) THEN
        RAISE EXCEPTION 'Ticket and round references must be provided together';
    END IF;
    IF p_file_metadata IS NULL OR jsonb_typeof(p_file_metadata) <> 'object' THEN
        RAISE EXCEPTION 'File metadata must be a JSON object';
    END IF;
    IF EXISTS (
        SELECT 1
          FROM jsonb_object_keys(p_file_metadata) AS keys(key)
         WHERE key NOT IN ('revision_id', 'md5', 'modified_at', 'filename', 'mime_type', 'size_bytes', 'sha256')
    ) THEN
        RAISE EXCEPTION 'File metadata contains an unsupported field';
    END IF;
    IF p_file_metadata ? 'size_bytes'
       AND (p_file_metadata->>'size_bytes') !~ '^[0-9]{1,9}$' THEN
        RAISE EXCEPTION 'Invalid file size metadata';
    END IF;
    IF p_file_metadata ? 'sha256'
       AND (p_file_metadata->>'sha256') !~ '^[a-f0-9]{64}$' THEN
        RAISE EXCEPTION 'Invalid source hash metadata';
    END IF;

    SELECT * INTO v_row
      FROM public.intake_requests r
     WHERE r.id = p_request_id
     FOR UPDATE;
    IF v_row.id IS NULL THEN
        RAISE EXCEPTION 'Intake request not found';
    END IF;
    IF v_row.claim_token IS DISTINCT FROM p_claim_token THEN
        RAISE EXCEPTION 'Intake claim token is stale';
    END IF;
    IF v_row.status <> 'processing' THEN
        RETURN v_row;
    END IF;

    v_client_code := v_row.client_code;
    IF p_resolved_client_id IS NOT NULL THEN
        SELECT upper(c.code) INTO v_client_code
          FROM public.clients c
         WHERE c.id = p_resolved_client_id AND c.is_active;
        IF v_client_code IS NULL OR v_client_code <> v_row.client_code THEN
            RAISE EXCEPTION 'Resolved client does not match the request';
        END IF;
    END IF;

    IF p_round_id IS NOT NULL THEN
        SELECT r.ticket_id INTO v_round_ticket_id
          FROM public.rounds r
         WHERE r.id = p_round_id;
        IF v_round_ticket_id IS NULL OR v_round_ticket_id <> p_ticket_id THEN
            RAISE EXCEPTION 'Round does not belong to the supplied ticket';
        END IF;
        IF NOT EXISTS (
            SELECT 1
              FROM public.tickets t
             WHERE t.id = p_ticket_id
               AND t.gate = v_row.gate
               AND t.client_id = COALESCE(p_resolved_client_id, v_row.client_id)
               AND t.status NOT IN ('Approved', 'Released')
        ) THEN
            RAISE EXCEPTION 'Ticket does not match this open intake request';
        END IF;
    END IF;

    UPDATE public.intake_requests
       SET status = p_status,
           safe_error_code = p_safe_error_code,
           reply_text = p_reply_text,
           ticket_id = p_ticket_id,
           round_id = p_round_id,
           client_id = COALESCE(p_resolved_client_id, client_id),
           file_revision_id = COALESCE(NULLIF(p_file_metadata->>'revision_id', ''), file_revision_id),
           file_md5 = COALESCE(NULLIF(p_file_metadata->>'md5', ''), file_md5),
           file_modified_at = COALESCE(NULLIF(p_file_metadata->>'modified_at', '')::timestamptz, file_modified_at),
           file_name = COALESCE(NULLIF(p_file_metadata->>'filename', ''), file_name),
           file_mime_type = COALESCE(NULLIF(p_file_metadata->>'mime_type', ''), file_mime_type),
           file_size_bytes = COALESCE(NULLIF(p_file_metadata->>'size_bytes', '')::bigint, file_size_bytes),
           file_sha256 = COALESCE(NULLIF(p_file_metadata->>'sha256', ''), file_sha256),
           claim_token = p_claim_token,
           lease_until = NULL,
           completed_at = now(),
           updated_at = now()
     WHERE id = p_request_id
     RETURNING * INTO v_row;

    v_key := CASE WHEN p_status = 'failed' THEN 'intake.failed' ELSE 'intake.completed' END;
    PERFORM public._log_activity(
        v_key, 'intake_request', v_row.id::TEXT, v_row.client_id,
        CASE WHEN p_status = 'failed' THEN 'Drive gate request failed safely'
             ELSE 'Drive gate request completed' END
    );
    RETURN v_row;
END;
$$;

REVOKE ALL ON FUNCTION public.create_intake_request(TEXT, TEXT, TEXT, TEXT, UUID, TEXT, TEXT, TEXT)
    FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.create_intake_request(TEXT, TEXT, TEXT, TEXT, UUID, TEXT, TEXT, TEXT)
    TO authenticated, service_role;

REVOKE ALL ON FUNCTION public.claim_intake_request(TEXT, INTEGER, UUID)
    FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.claim_intake_request(TEXT, INTEGER, UUID) TO service_role;

REVOKE ALL ON FUNCTION public.complete_intake_request(UUID, UUID, TEXT, TEXT, TEXT, UUID, UUID, UUID, JSONB)
    FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.complete_intake_request(UUID, UUID, TEXT, TEXT, TEXT, UUID, UUID, UUID, JSONB)
    TO service_role;
