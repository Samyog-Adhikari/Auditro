-- Enforce verified mail identity, client membership, and Drive metadata pinning.

ALTER TABLE public.intake_requests
    ADD COLUMN IF NOT EXISTS sender_authenticated BOOLEAN NOT NULL DEFAULT FALSE;

DROP FUNCTION IF EXISTS public.create_intake_request(TEXT, TEXT, TEXT, TEXT, UUID, TEXT, TEXT, TEXT);

CREATE OR REPLACE FUNCTION public.create_intake_request(
    p_channel TEXT,
    p_request_key TEXT,
    p_message_id TEXT,
    p_sender_email TEXT,
    p_sender_authenticated BOOLEAN,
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
        IF p_sender_authenticated IS DISTINCT FROM FALSE THEN
            RAISE EXCEPTION 'App requests cannot assert email authentication';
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
        IF p_sender_authenticated IS DISTINCT FROM TRUE THEN
            RAISE EXCEPTION 'Authenticated company mail is required';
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
        channel, request_key, message_id, actor_id, sender_email, sender_authenticated,
        client_id, client_code, gate, drive_file_id
    ) VALUES (
        p_channel,
        v_request_key,
        CASE WHEN p_channel = 'email' THEN btrim(p_message_id) ELSE NULL END,
        CASE WHEN p_channel = 'app' THEN auth.uid() ELSE NULL END,
        CASE WHEN p_channel = 'email' THEN v_sender_email ELSE NULL END,
        p_sender_authenticated,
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
           OR v_row.sender_authenticated <> p_sender_authenticated
           OR (p_channel = 'app' AND (v_row.actor_id <> auth.uid() OR v_row.client_id <> p_client_id))
           OR (p_channel = 'email' AND (
                v_row.message_id <> btrim(p_message_id) OR v_row.sender_email <> v_sender_email
           )) THEN
            RAISE EXCEPTION 'Intake idempotency key conflicts with an existing request';
        END IF;
        RETURN to_jsonb(v_row) - ARRAY['claim_token', 'claimed_by', 'lease_until', 'sender_authenticated'];
    END IF;

    PERFORM public._log_activity(
        'intake.created', 'intake_request', v_row.id::TEXT, v_row.client_id,
        'Drive gate request queued'
    );
    RETURN to_jsonb(v_row) - ARRAY['claim_token', 'claimed_by', 'lease_until', 'sender_authenticated'];
END;
$$;

CREATE OR REPLACE FUNCTION public.authorize_email_intake(p_request_id UUID, p_claim_token UUID)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_row public.intake_requests;
    v_actor_id UUID;
    v_actor_role TEXT;
    v_client_id UUID;
    v_match_count INTEGER;
BEGIN
    IF auth.role() <> 'service_role' THEN
        RAISE EXCEPTION 'Email intake authorization is server-only';
    END IF;

    SELECT * INTO v_row
      FROM public.intake_requests r
     WHERE r.id = p_request_id
     FOR UPDATE;
    IF v_row.id IS NULL THEN
        RAISE EXCEPTION 'Intake request not found';
    END IF;
    IF v_row.status <> 'processing'
       OR v_row.claim_token IS DISTINCT FROM p_claim_token
       OR v_row.lease_until IS NULL
       OR v_row.lease_until <= now() THEN
        RAISE EXCEPTION 'Intake worker claim is missing or expired';
    END IF;
    IF v_row.channel <> 'email' OR NOT v_row.sender_authenticated THEN
        RETURN jsonb_build_object(
            'request_id', v_row.id,
            'authorized', FALSE,
            'safe_error_code', 'sender_not_authenticated'
        );
    END IF;

    SELECT count(*)::INTEGER
      INTO v_match_count
      FROM public.profiles p
     WHERE p.is_active
       AND (lower(p.email) = v_row.sender_email OR lower(COALESCE(p.google_email, '')) = v_row.sender_email);
    IF v_match_count <> 1 THEN
        RETURN jsonb_build_object(
            'request_id', v_row.id,
            'authorized', FALSE,
            'safe_error_code', 'sender_not_authorized'
        );
    END IF;

    SELECT p.id, p.role
      INTO v_actor_id, v_actor_role
      FROM public.profiles p
     WHERE p.is_active
       AND (lower(p.email) = v_row.sender_email OR lower(COALESCE(p.google_email, '')) = v_row.sender_email)
     LIMIT 1;

    SELECT c.id
      INTO v_client_id
      FROM public.clients c
     WHERE c.is_active AND upper(c.code) = v_row.client_code;
    IF v_client_id IS NULL THEN
        RETURN jsonb_build_object(
            'request_id', v_row.id,
            'authorized', FALSE,
            'safe_error_code', 'client_not_available'
        );
    END IF;
    IF v_actor_role NOT IN ('admin', 'partner') AND NOT EXISTS (
        SELECT 1
          FROM public.client_members cm
         WHERE cm.client_id = v_client_id
           AND cm.user_id = v_actor_id
           AND cm.can_view_files
    ) THEN
        RETURN jsonb_build_object(
            'request_id', v_row.id,
            'authorized', FALSE,
            'safe_error_code', 'client_not_authorized'
        );
    END IF;

    UPDATE public.intake_requests
       SET actor_id = v_actor_id,
           client_id = v_client_id,
           updated_at = now()
     WHERE id = v_row.id
     RETURNING * INTO v_row;

    PERFORM public._log_activity(
        'intake.sender_authorized', 'intake_request', v_row.id::TEXT, v_row.client_id,
        'Email sender and client authorization passed'
    );
    RETURN jsonb_build_object(
        'request_id', v_row.id,
        'authorized', TRUE,
        'actor_id', v_actor_id,
        'client_id', v_client_id,
        'safe_error_code', NULL
    );
END;
$$;

CREATE OR REPLACE FUNCTION public.pin_intake_file_metadata(
    p_request_id UUID,
    p_claim_token UUID,
    p_file_metadata JSONB
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_row public.intake_requests;
    v_drive_file_id TEXT;
    v_revision_id TEXT;
    v_md5 TEXT;
    v_modified_at TIMESTAMPTZ;
    v_filename TEXT;
    v_mime_type TEXT;
    v_size_bytes BIGINT;
BEGIN
    IF auth.role() <> 'service_role' THEN
        RAISE EXCEPTION 'Drive metadata pinning is worker-only';
    END IF;
    IF p_file_metadata IS NULL OR jsonb_typeof(p_file_metadata) <> 'object' THEN
        RAISE EXCEPTION 'File metadata must be a JSON object';
    END IF;
    IF NOT (p_file_metadata ? 'drive_file_id')
       OR NOT (p_file_metadata ? 'revision_id')
       OR NOT (p_file_metadata ? 'md5')
       OR NOT (p_file_metadata ? 'modified_at')
       OR NOT (p_file_metadata ? 'filename')
       OR NOT (p_file_metadata ? 'mime_type')
       OR NOT (p_file_metadata ? 'size_bytes') THEN
        RAISE EXCEPTION 'Drive file metadata is incomplete';
    END IF;
    IF EXISTS (
        SELECT 1
          FROM jsonb_object_keys(p_file_metadata) AS keys(key)
         WHERE key NOT IN ('drive_file_id', 'revision_id', 'md5', 'modified_at', 'filename', 'mime_type', 'size_bytes')
    ) THEN
        RAISE EXCEPTION 'File metadata contains an unsupported field';
    END IF;

    v_drive_file_id := p_file_metadata->>'drive_file_id';
    v_revision_id := NULLIF(p_file_metadata->>'revision_id', '');
    v_md5 := NULLIF(p_file_metadata->>'md5', '');
    v_modified_at := NULLIF(p_file_metadata->>'modified_at', '')::timestamptz;
    v_filename := NULLIF(p_file_metadata->>'filename', '');
    v_mime_type := NULLIF(p_file_metadata->>'mime_type', '');
    IF (p_file_metadata->>'size_bytes') !~ '^[0-9]{1,9}$' THEN
        RAISE EXCEPTION 'Drive file size is invalid';
    END IF;
    v_size_bytes := (p_file_metadata->>'size_bytes')::BIGINT;
    IF v_mime_type IS DISTINCT FROM 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
       OR v_filename IS NULL OR lower(v_filename) NOT LIKE '%.xlsx'
       OR v_size_bytes IS NULL OR v_size_bytes NOT BETWEEN 1 AND 26214400 THEN
        RAISE EXCEPTION 'Drive file type or size is unsupported';
    END IF;
    IF v_revision_id IS NULL OR v_revision_id !~ '^[A-Za-z0-9_-]{1,200}$' THEN
        RAISE EXCEPTION 'A pinned Drive revision is required';
    END IF;
    IF v_md5 IS NULL OR v_md5 !~ '^[A-Fa-f0-9]{32}$' THEN
        RAISE EXCEPTION 'A Drive checksum is required';
    END IF;

    SELECT * INTO v_row
      FROM public.intake_requests r
     WHERE r.id = p_request_id
     FOR UPDATE;
    IF v_row.id IS NULL OR v_row.status <> 'processing'
       OR v_row.claim_token IS DISTINCT FROM p_claim_token
       OR v_row.lease_until IS NULL
       OR v_row.lease_until <= now() THEN
        RAISE EXCEPTION 'Intake worker claim is missing or expired';
    END IF;
    IF v_row.client_id IS NULL OR v_row.actor_id IS NULL THEN
        RAISE EXCEPTION 'Staff and client authorization must pass before Drive metadata pinning';
    END IF;
    IF v_drive_file_id IS DISTINCT FROM v_row.drive_file_id THEN
        RAISE EXCEPTION 'Drive file ID does not match the intake request';
    END IF;
    IF v_row.file_revision_id IS NOT NULL AND (
        v_row.file_revision_id <> v_revision_id
        OR v_row.file_md5 <> v_md5
        OR v_row.file_modified_at <> v_modified_at
    ) THEN
        RAISE EXCEPTION 'Drive source changed after metadata was pinned';
    END IF;

    UPDATE public.intake_requests
       SET file_revision_id = v_revision_id,
           file_md5 = v_md5,
           file_modified_at = v_modified_at,
           file_name = v_filename,
           file_mime_type = v_mime_type,
           file_size_bytes = v_size_bytes,
           updated_at = now()
     WHERE id = v_row.id
     RETURNING * INTO v_row;

    PERFORM public._log_activity(
        'intake.file_pinned', 'intake_request', v_row.id::TEXT, v_row.client_id,
        'Authorized Drive file revision pinned'
    );
    RETURN to_jsonb(v_row) - ARRAY['claim_token', 'claimed_by', 'lease_until', 'sender_authenticated'];
END;
$$;

REVOKE ALL ON FUNCTION public.create_intake_request(TEXT, TEXT, TEXT, TEXT, BOOLEAN, UUID, TEXT, TEXT, TEXT)
    FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.create_intake_request(TEXT, TEXT, TEXT, TEXT, BOOLEAN, UUID, TEXT, TEXT, TEXT)
    TO authenticated, service_role;

REVOKE ALL ON FUNCTION public.authorize_email_intake(UUID, UUID) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.authorize_email_intake(UUID, UUID) TO service_role;

REVOKE ALL ON FUNCTION public.pin_intake_file_metadata(UUID, UUID, JSONB)
    FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.pin_intake_file_metadata(UUID, UUID, JSONB) TO service_role;
