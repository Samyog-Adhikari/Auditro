-- Worker authorization, bounded retry leases, and atomic ticket/round persistence.
ALTER TABLE public.intake_requests
    ADD COLUMN IF NOT EXISTS next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT now();
CREATE INDEX IF NOT EXISTS ix_intake_requests_worker_retry
    ON public.intake_requests (next_attempt_at, created_at)
    WHERE status IN ('queued', 'processing');
CREATE INDEX IF NOT EXISTS ix_documents_drive_revision
    ON public.documents (drive_file_id, drive_revision_id)
    WHERE drive_file_id IS NOT NULL;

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
    IF p_lease_seconds IS NULL OR p_lease_seconds NOT BETWEEN 30 AND 900 THEN
        RAISE EXCEPTION 'Worker lease must be between 30 and 900 seconds';
    END IF;

    UPDATE public.intake_requests
       SET status = 'failed',
           claim_token = NULL,
           claimed_by = NULL,
           lease_until = NULL,
           safe_error_code = 'processing_attempts_exhausted',
           reply_text = 'We could not process this request automatically. Please contact the firm.',
           completed_at = now(),
           updated_at = now()
     WHERE status = 'processing'
       AND lease_until <= now()
       AND attempt_count >= max_attempts;

    SELECT * INTO v_row
      FROM public.intake_requests r
     WHERE r.attempt_count < r.max_attempts
       AND r.next_attempt_at <= now()
       AND (p_request_id IS NULL OR r.id = p_request_id)
       AND (r.status = 'queued' OR (r.status = 'processing' AND r.lease_until <= now()))
     ORDER BY r.next_attempt_at, r.created_at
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

CREATE OR REPLACE FUNCTION public.authorize_app_intake(p_request_id UUID, p_claim_token UUID)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_row public.intake_requests;
    v_role TEXT;
BEGIN
    IF auth.role() <> 'service_role' THEN
        RAISE EXCEPTION 'App intake authorization is server-only';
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
    IF v_row.channel <> 'app' OR v_row.actor_id IS NULL OR v_row.client_id IS NULL THEN
        RETURN jsonb_build_object(
            'request_id', v_row.id,
            'authorized', FALSE,
            'safe_error_code', 'app_actor_not_available'
        );
    END IF;

    SELECT p.role INTO v_role
      FROM public.profiles p
     WHERE p.id = v_row.actor_id AND p.is_active;
    IF v_role IS NULL THEN
        RETURN jsonb_build_object(
            'request_id', v_row.id,
            'authorized', FALSE,
            'safe_error_code', 'staff_not_active'
        );
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM public.clients c
         WHERE c.id = v_row.client_id
           AND c.is_active
           AND upper(c.code) = v_row.client_code
    ) THEN
        RETURN jsonb_build_object(
            'request_id', v_row.id,
            'authorized', FALSE,
            'safe_error_code', 'client_not_available'
        );
    END IF;
    IF v_role NOT IN ('admin', 'partner') AND NOT EXISTS (
        SELECT 1
          FROM public.client_members cm
         WHERE cm.client_id = v_row.client_id
           AND cm.user_id = v_row.actor_id
           AND cm.can_view_files
    ) THEN
        RETURN jsonb_build_object(
            'request_id', v_row.id,
            'authorized', FALSE,
            'safe_error_code', 'client_not_authorized'
        );
    END IF;
    RETURN jsonb_build_object(
        'request_id', v_row.id,
        'authorized', TRUE,
        'actor_id', v_row.actor_id,
        'client_id', v_row.client_id,
        'safe_error_code', NULL
    );
END;
$$;

CREATE OR REPLACE FUNCTION public.release_intake_request(
    p_request_id UUID,
    p_claim_token UUID,
    p_retry_after_seconds INTEGER,
    p_safe_error_code TEXT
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
        RAISE EXCEPTION 'Only the automation worker can release an intake request';
    END IF;
    IF p_retry_after_seconds IS NULL OR p_retry_after_seconds NOT BETWEEN 15 AND 3600 THEN
        RAISE EXCEPTION 'Retry delay must be between 15 and 3600 seconds';
    END IF;
    IF p_safe_error_code IS NULL OR p_safe_error_code !~ '^[a-z][a-z0-9_]{1,63}$' THEN
        RAISE EXCEPTION 'A safe error code is required';
    END IF;

    SELECT * INTO v_row
      FROM public.intake_requests r
     WHERE r.id = p_request_id
     FOR UPDATE;
    IF v_row.id IS NULL THEN
        RAISE EXCEPTION 'Intake request not found';
    END IF;
    IF v_row.status <> 'processing' OR v_row.claim_token IS DISTINCT FROM p_claim_token THEN
        RAISE EXCEPTION 'Intake worker claim is stale';
    END IF;

    IF v_row.attempt_count >= v_row.max_attempts THEN
        UPDATE public.intake_requests
           SET status = 'failed',
               safe_error_code = p_safe_error_code,
               reply_text = 'We could not process this request automatically. Please contact the firm.',
               claim_token = NULL,
               claimed_by = NULL,
               lease_until = NULL,
               completed_at = now(),
               updated_at = now()
         WHERE id = v_row.id
         RETURNING * INTO v_row;
        PERFORM public._log_activity(
            'intake.failed', 'intake_request', v_row.id::TEXT, v_row.client_id,
            'Drive gate worker reached its retry limit'
        );
    ELSE
        UPDATE public.intake_requests
           SET status = 'queued',
               safe_error_code = p_safe_error_code,
               claim_token = NULL,
               claimed_by = NULL,
               lease_until = NULL,
               next_attempt_at = now() + make_interval(secs => p_retry_after_seconds),
               updated_at = now()
         WHERE id = v_row.id
         RETURNING * INTO v_row;
    END IF;
    RETURN v_row;
END;
$$;

CREATE OR REPLACE FUNCTION public.submit_intake_check_result(
    p_request_id UUID,
    p_claim_token UUID,
    p_date_bs TEXT,
    p_rule_set_version TEXT,
    p_passed BOOLEAN,
    p_needs_verification BOOLEAN,
    p_blockers INTEGER,
    p_majors INTEGER,
    p_minors INTEGER,
    p_infos INTEGER,
    p_findings JSONB,
    p_submission_data JSONB,
    p_source_sha256 TEXT
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_request public.intake_requests;
    v_actor public.profiles;
    v_ticket public.tickets;
    v_round public.rounds;
    v_existing_round public.rounds;
    v_existing_ticket public.tickets;
    v_finding JSONB;
    v_ticket_no TEXT;
    v_bs_year INTEGER;
    v_round_no INTEGER;
    v_round_result TEXT;
    v_reply TEXT;
    v_reply_status TEXT;
    v_existing_sha256 TEXT;
BEGIN
    IF auth.role() <> 'service_role' THEN
        RAISE EXCEPTION 'Drive intake result persistence is worker-only';
    END IF;
    IF p_date_bs IS NULL OR p_date_bs !~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$' THEN
        RAISE EXCEPTION 'A valid BS check date is required';
    END IF;
    IF p_rule_set_version IS NULL OR length(p_rule_set_version) NOT BETWEEN 1 AND 64 THEN
        RAISE EXCEPTION 'Rule set version is required';
    END IF;
    IF p_passed IS NULL OR p_needs_verification IS NULL
       OR p_blockers IS NULL OR p_majors IS NULL OR p_minors IS NULL OR p_infos IS NULL THEN
        RAISE EXCEPTION 'Gate result and finding counts are required';
    END IF;
    IF p_blockers < 0 OR p_majors < 0 OR p_minors < 0 OR p_infos < 0 THEN
        RAISE EXCEPTION 'Finding counts cannot be negative';
    END IF;
    IF p_passed AND (p_blockers > 0 OR p_majors > 0) THEN
        RAISE EXCEPTION 'A passing result cannot contain blocking findings';
    END IF;
    IF jsonb_typeof(COALESCE(p_findings, '[]'::jsonb)) <> 'array' THEN
        RAISE EXCEPTION 'Findings must be a JSON array';
    END IF;
    IF p_source_sha256 IS NULL OR p_source_sha256 !~ '^[a-f0-9]{64}$' THEN
        RAISE EXCEPTION 'A valid local file hash is required';
    END IF;

    SELECT * INTO v_request
      FROM public.intake_requests r
     WHERE r.id = p_request_id
     FOR UPDATE;
    IF v_request.id IS NULL THEN
        RAISE EXCEPTION 'Intake request not found';
    END IF;
    IF v_request.claim_token IS DISTINCT FROM p_claim_token THEN
        RAISE EXCEPTION 'Intake worker claim is stale';
    END IF;
    IF v_request.status IN ('needs_verification', 'ready_for_review')
       AND v_request.ticket_id IS NOT NULL AND v_request.round_id IS NOT NULL THEN
        SELECT * INTO v_ticket FROM public.tickets WHERE id = v_request.ticket_id;
        IF v_ticket.id IS NULL THEN
            RAISE EXCEPTION 'Previously submitted intake ticket is missing';
        END IF;
        SELECT * INTO v_existing_round
          FROM public.rounds r
         WHERE r.id = v_request.round_id;
        RETURN jsonb_build_object(
            'ticket', jsonb_build_object(
                'id', v_ticket.id,
                'ticket_no', v_ticket.ticket_no,
                'client_id', v_ticket.client_id,
                'client_code', v_request.client_code,
                'gate', v_ticket.gate,
                'status', v_ticket.status,
                'current_round', v_ticket.current_round,
                'submitted_by', v_ticket.submitter_id,
                'created_at', v_ticket.created_at,
                'updated_at', v_ticket.updated_at
            ),
            'round_id', v_request.round_id,
            'round_no', v_existing_round.round_no,
            'needs_verification', v_request.status = 'needs_verification',
            'reply_text', COALESCE(v_request.reply_text, ''),
            'replayed', TRUE
        );
    END IF;
    IF v_request.status <> 'processing'
       OR v_request.lease_until IS NULL
       OR v_request.lease_until <= now() THEN
        RAISE EXCEPTION 'Intake worker claim is missing or expired';
    END IF;
    IF v_request.gate <> 'bill' OR v_request.actor_id IS NULL OR v_request.client_id IS NULL THEN
        RAISE EXCEPTION 'Authorized #bill staff and client are required';
    END IF;
    IF v_request.file_revision_id IS NULL OR v_request.file_md5 IS NULL
       OR v_request.file_name IS NULL OR v_request.file_mime_type IS NULL
       OR v_request.file_size_bytes IS NULL THEN
        RAISE EXCEPTION 'Drive file metadata must be pinned before submission';
    END IF;
    IF p_source_sha256 IS NULL OR length(p_source_sha256) <> 64 THEN
        RAISE EXCEPTION 'A valid local file hash is required';
    END IF;

    SELECT * INTO v_actor
      FROM public.profiles p
     WHERE p.id = v_request.actor_id AND p.is_active;
    IF v_actor.id IS NULL THEN
        RAISE EXCEPTION 'Intake staff member is not active';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM public.clients c
         WHERE c.id = v_request.client_id
           AND c.is_active AND upper(c.code) = v_request.client_code
    ) THEN
        RAISE EXCEPTION 'Intake client is not active or does not match';
    END IF;
    IF v_actor.role NOT IN ('admin', 'partner') AND NOT EXISTS (
        SELECT 1 FROM public.client_members cm
         WHERE cm.client_id = v_request.client_id
           AND cm.user_id = v_actor.id
           AND cm.can_view_files
    ) THEN
        RAISE EXCEPTION 'Intake staff member lacks client file access';
    END IF;

    PERFORM pg_advisory_xact_lock(
        hashtextextended(v_request.client_id::TEXT || ':' || v_request.drive_file_id, 0)
    );

    SELECT r, t, d.sha256
      INTO v_existing_round, v_existing_ticket, v_existing_sha256
      FROM public.documents d
      JOIN public.rounds r ON r.id = d.round_id
      JOIN public.tickets t ON t.id = r.ticket_id
     WHERE d.drive_file_id = v_request.drive_file_id
       AND d.drive_revision_id = v_request.file_revision_id
       AND t.client_id = v_request.client_id
       AND t.gate = v_request.gate
     ORDER BY r.round_no DESC
     LIMIT 1
     FOR UPDATE OF t;
    IF v_existing_ticket.id IS NOT NULL THEN
        IF v_existing_sha256 IS DISTINCT FROM p_source_sha256 THEN
            RAISE EXCEPTION 'Pinned Drive revision content does not match its prior check';
        END IF;
        UPDATE public.intake_requests
           SET status = CASE WHEN v_existing_ticket.status = 'NeedsVerification'
                             THEN 'needs_verification' ELSE 'ready_for_review' END,
               ticket_id = v_existing_ticket.id,
               round_id = v_existing_round.id,
               file_sha256 = p_source_sha256,
               reply_text = format(
                   'This Drive file revision was already checked under ticket %s. Current ticket status: %s.',
                   v_existing_ticket.ticket_no, v_existing_ticket.status
               ),
               claim_token = p_claim_token,
               lease_until = NULL,
               completed_at = now(),
               updated_at = now()
         WHERE id = v_request.id
         RETURNING * INTO v_request;
        RETURN jsonb_build_object(
            'ticket', jsonb_build_object(
                'id', v_existing_ticket.id,
                'ticket_no', v_existing_ticket.ticket_no,
                'client_id', v_existing_ticket.client_id,
                'client_code', v_request.client_code,
                'gate', v_existing_ticket.gate,
                'status', v_existing_ticket.status,
                'current_round', v_existing_ticket.current_round,
                'submitted_by', v_existing_ticket.submitter_id,
                'created_at', v_existing_ticket.created_at,
                'updated_at', v_existing_ticket.updated_at
            ),
            'round_id', v_existing_round.id,
            'round_no', v_existing_round.round_no,
            'needs_verification', v_existing_ticket.status = 'NeedsVerification',
            'reply_text', v_request.reply_text,
            'replayed', TRUE
        );
    END IF;

    SELECT t.* INTO v_existing_ticket
      FROM public.documents d
      JOIN public.rounds r ON r.id = d.round_id
      JOIN public.tickets t ON t.id = r.ticket_id
     WHERE d.drive_file_id = v_request.drive_file_id
       AND t.client_id = v_request.client_id
       AND t.gate = v_request.gate
     ORDER BY r.round_no DESC
     LIMIT 1
     FOR UPDATE OF t;
    IF v_existing_ticket.id IS NOT NULL THEN
        IF v_existing_ticket.status IN (
            'Approved', 'Released', 'Rejected', 'Cancelled', 'AwaitingFinalApproval'
        ) THEN
            RAISE EXCEPTION 'Final or approval-stage tickets cannot accept another Drive revision';
        END IF;
        v_ticket := v_existing_ticket;
        v_round_no := v_ticket.current_round + 1;
        UPDATE public.tickets
           SET current_round = v_round_no,
               rule_set_version = p_rule_set_version,
               status = CASE WHEN p_needs_verification THEN 'NeedsVerification'
                             WHEN p_passed THEN 'ReadyForApproval' ELSE 'Failed' END,
               updated_at = now()
         WHERE id = v_ticket.id
         RETURNING * INTO v_ticket;
    ELSE
        v_bs_year := split_part(p_date_bs, '-', 1)::INTEGER;
        v_ticket_no := public.next_ticket_no(v_bs_year);
        v_round_no := 1;
        INSERT INTO public.tickets (
            ticket_no, gate, origin, client_id, submitter_id, status,
            current_round, rule_set_version
        ) VALUES (
            v_ticket_no, v_request.gate, 'drive', v_request.client_id, v_request.actor_id,
            CASE WHEN p_needs_verification THEN 'NeedsVerification'
                 WHEN p_passed THEN 'ReadyForApproval' ELSE 'Failed' END,
            1, p_rule_set_version
        ) RETURNING * INTO v_ticket;
    END IF;

    v_round_result := CASE WHEN p_needs_verification THEN 'pending'
                           WHEN p_passed THEN 'passed' ELSE 'failed' END;
    INSERT INTO public.rounds (
        ticket_id, round_no, submitted_by, submission_hash, rule_set_version, result,
        blockers, majors, minors, infos, checked_at
    ) VALUES (
        v_ticket.id, v_round_no, v_request.actor_id, p_source_sha256,
        p_rule_set_version, v_round_result, p_blockers, p_majors, p_minors, p_infos, now()
    ) RETURNING * INTO v_round;

    IF p_submission_data IS NOT NULL THEN
        INSERT INTO public.submissions (round_id, gate, data)
        VALUES (v_round.id, v_request.gate, p_submission_data);
    END IF;
    INSERT INTO public.documents (
        round_id, drive_file_id, drive_revision_id, drive_md5, sha256,
        filename, mime, size_bytes, pages, capture_type
    ) VALUES (
        v_round.id, v_request.drive_file_id, v_request.file_revision_id, v_request.file_md5,
        p_source_sha256, v_request.file_name, v_request.file_mime_type,
        v_request.file_size_bytes::INTEGER, 1, 'excel'
    );

    FOR v_finding IN SELECT value FROM jsonb_array_elements(COALESCE(p_findings, '[]'::jsonb))
    LOOP
        INSERT INTO public.findings (
            round_id, rule_id, severity, message, fix_hint, location,
            wiki_ref, status_vs_previous, details
        ) VALUES (
            v_round.id,
            v_finding->>'rule_id',
            v_finding->>'severity',
            v_finding->>'message',
            NULLIF(v_finding->>'fix_hint', ''),
            NULLIF(v_finding->'location', 'null'::jsonb),
            NULLIF(v_finding->>'wiki_ref', ''),
            COALESCE(v_finding->>'status_vs_previous', 'new'),
            jsonb_strip_nulls(jsonb_build_object(
                'references', v_finding->'references',
                'evidence_confidence', v_finding->'evidence_confidence'
            ))
        );
    END LOOP;

    v_reply_status := CASE WHEN p_needs_verification THEN 'Needs verification in Auditro'
                           WHEN p_passed THEN 'The bill gate passed; senior approval is still required'
                           ELSE 'Findings need staff review' END;
    v_reply := format(
        'Bill gate check for ticket %s: %s. Findings: %s blocker(s), %s major(s), %s minor(s), %s info.',
        v_ticket.ticket_no, v_reply_status, p_blockers, p_majors, p_minors, p_infos
    );
    UPDATE public.intake_requests
       SET status = CASE WHEN p_needs_verification THEN 'needs_verification' ELSE 'ready_for_review' END,
           file_sha256 = p_source_sha256,
           ticket_id = v_ticket.id,
           round_id = v_round.id,
           safe_error_code = NULL,
           reply_text = v_reply,
           claim_token = p_claim_token,
           lease_until = NULL,
           completed_at = now(),
           updated_at = now()
     WHERE id = v_request.id
     RETURNING * INTO v_request;

    INSERT INTO public.activity_log (
        actor_id, actor_name, action, entity_type, entity_id, client_id, summary,
        app_version, correlation_id
    ) VALUES (
        v_actor.id, v_actor.full_name, 'ticket.submitted', 'ticket', v_ticket.ticket_no,
        v_ticket.client_id, 'Drive gate check submitted by worker', '0.3.0', v_request.id::TEXT
    );
    INSERT INTO public.activity_log (
        actor_id, actor_name, action, entity_type, entity_id, client_id, summary,
        app_version, correlation_id
    ) VALUES (
        v_actor.id, v_actor.full_name, 'intake.completed', 'intake_request', v_request.id::TEXT,
        v_request.client_id, 'Drive gate request completed', '0.3.0', v_request.id::TEXT
    );

    RETURN jsonb_build_object(
        'ticket', jsonb_build_object(
            'id', v_ticket.id,
            'ticket_no', v_ticket.ticket_no,
            'client_id', v_ticket.client_id,
            'client_code', v_request.client_code,
            'gate', v_ticket.gate,
            'status', v_ticket.status,
            'current_round', v_ticket.current_round,
            'submitted_by', v_ticket.submitter_id,
            'created_at', v_ticket.created_at,
            'updated_at', v_ticket.updated_at
        ),
        'round_id', v_round.id,
        'round_no', v_round.round_no,
        'needs_verification', p_needs_verification,
        'reply_text', v_reply,
        'replayed', FALSE
    );
END;
$$;

REVOKE ALL ON FUNCTION public.authorize_app_intake(UUID, UUID) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.authorize_app_intake(UUID, UUID) TO service_role;
REVOKE ALL ON FUNCTION public.release_intake_request(UUID, UUID, INTEGER, TEXT)
    FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.release_intake_request(UUID, UUID, INTEGER, TEXT) TO service_role;
REVOKE ALL ON FUNCTION public.submit_intake_check_result(
    UUID, UUID, TEXT, TEXT, BOOLEAN, BOOLEAN, INTEGER, INTEGER, INTEGER, INTEGER, JSONB, JSONB, TEXT
) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.submit_intake_check_result(
    UUID, UUID, TEXT, TEXT, BOOLEAN, BOOLEAN, INTEGER, INTEGER, INTEGER, INTEGER, JSONB, JSONB, TEXT
) TO service_role;
