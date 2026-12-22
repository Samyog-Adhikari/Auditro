-- Store private ticket source files and atomically link OCR/field evidence.
ALTER TABLE public.documents
    ADD COLUMN IF NOT EXISTS storage_path TEXT;

ALTER TABLE public.ocr_pages
    ADD COLUMN IF NOT EXISTS image_path TEXT;
ALTER TABLE public.ocr_pages
    ADD COLUMN IF NOT EXISTS width INTEGER NOT NULL DEFAULT 0;
ALTER TABLE public.ocr_pages
    ADD COLUMN IF NOT EXISTS height INTEGER NOT NULL DEFAULT 0;

INSERT INTO storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
VALUES (
    'auditro-source-documents',
    'auditro-source-documents',
    FALSE,
    52428800,
    ARRAY[
        'application/pdf',
        'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        'image/png', 'image/jpeg', 'image/tiff', 'image/bmp', 'image/webp',
        'application/octet-stream'
    ]
)
ON CONFLICT (id) DO UPDATE
SET public = FALSE,
    file_size_limit = EXCLUDED.file_size_limit,
    allowed_mime_types = EXCLUDED.allowed_mime_types;

CREATE OR REPLACE FUNCTION public.auditro_storage_client_id(p_path TEXT)
RETURNS UUID
LANGUAGE plpgsql
IMMUTABLE
SET search_path = public, storage
AS $$
DECLARE
    v_folder TEXT[];
BEGIN
    v_folder := storage.foldername(p_path);
    IF array_length(v_folder, 1) < 2 THEN
        RETURN NULL;
    END IF;
    RETURN v_folder[1]::UUID;
EXCEPTION WHEN OTHERS THEN
    RETURN NULL;
END;
$$;
REVOKE ALL ON FUNCTION public.auditro_storage_client_id(TEXT) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.auditro_storage_client_id(TEXT) TO authenticated;

DROP POLICY IF EXISTS auditro_source_select ON storage.objects;
CREATE POLICY auditro_source_select ON storage.objects
    FOR SELECT TO authenticated
    USING (
        bucket_id = 'auditro-source-documents'
        AND (
            (storage.foldername(name))[2] = auth.uid()::TEXT
            OR (
                public.current_staff_role() <> 'junior'
                AND public.has_client_access(public.auditro_storage_client_id(name))
            )
        )
        AND public.has_client_access(public.auditro_storage_client_id(name))
    );

DROP POLICY IF EXISTS auditro_source_insert ON storage.objects;
CREATE POLICY auditro_source_insert ON storage.objects
    FOR INSERT TO authenticated
    WITH CHECK (
        bucket_id = 'auditro-source-documents'
        AND public.is_active_staff()
        AND (storage.foldername(name))[2] = auth.uid()::TEXT
        AND public.has_client_access(public.auditro_storage_client_id(name))
    );

DROP POLICY IF EXISTS auditro_source_delete_own_pending ON storage.objects;
CREATE POLICY auditro_source_delete_own_pending ON storage.objects
    FOR DELETE TO authenticated
    USING (
        bucket_id = 'auditro-source-documents'
        AND (storage.foldername(name))[2] = auth.uid()::TEXT
        AND public.has_client_access(public.auditro_storage_client_id(name))
        AND NOT EXISTS (
            SELECT 1 FROM public.documents d WHERE d.storage_path = name
        )
    );

DROP POLICY IF EXISTS submissions_select_ticket_scope ON public.submissions;
CREATE POLICY submissions_select_ticket_scope ON public.submissions
    FOR SELECT TO authenticated
    USING (
        EXISTS (
            SELECT 1
              FROM public.rounds r
              JOIN public.tickets t ON t.id = r.ticket_id
             WHERE r.id = submissions.round_id
               AND public.is_active_staff()
               AND (
                   t.submitter_id = auth.uid()
                   OR (
                       public.current_staff_role() <> 'junior'
                       AND public.has_client_access(t.client_id)
                   )
               )
        )
    );

DROP POLICY IF EXISTS documents_select_ticket_scope ON public.documents;
CREATE POLICY documents_select_ticket_scope ON public.documents
    FOR SELECT TO authenticated
    USING (
        EXISTS (
            SELECT 1
              FROM public.rounds r
              JOIN public.tickets t ON t.id = r.ticket_id
             WHERE r.id = documents.round_id
               AND public.is_active_staff()
               AND (
                   t.submitter_id = auth.uid()
                   OR (
                       public.current_staff_role() <> 'junior'
                       AND public.has_client_access(t.client_id)
                   )
               )
        )
    );

DROP POLICY IF EXISTS ocr_pages_select_ticket_scope ON public.ocr_pages;
CREATE POLICY ocr_pages_select_ticket_scope ON public.ocr_pages
    FOR SELECT TO authenticated
    USING (
        EXISTS (
            SELECT 1
              FROM public.documents d
              JOIN public.rounds r ON r.id = d.round_id
              JOIN public.tickets t ON t.id = r.ticket_id
             WHERE d.id = ocr_pages.document_id
               AND public.is_active_staff()
               AND (
                   t.submitter_id = auth.uid()
                   OR (
                       public.current_staff_role() <> 'junior'
                       AND public.has_client_access(t.client_id)
                   )
               )
        )
    );

DROP POLICY IF EXISTS extracted_fields_select_ticket_scope ON public.extracted_fields;
CREATE POLICY extracted_fields_select_ticket_scope ON public.extracted_fields
    FOR SELECT TO authenticated
    USING (
        EXISTS (
            SELECT 1
              FROM public.rounds r
              JOIN public.tickets t ON t.id = r.ticket_id
             WHERE r.id = extracted_fields.round_id
               AND public.is_active_staff()
               AND (
                   t.submitter_id = auth.uid()
                   OR (
                       public.current_staff_role() <> 'junior'
                       AND public.has_client_access(t.client_id)
                   )
               )
        )
    );

CREATE OR REPLACE FUNCTION public.submit_check_result_with_source(
    p_client_id UUID,
    p_submitted_by UUID,
    p_gate TEXT,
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
    p_source_document JSONB,
    p_ocr_pages JSONB,
    p_extracted_fields JSONB,
    p_ticket_id UUID DEFAULT NULL
)
RETURNS public.tickets
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, storage
AS $$
DECLARE
    v_ticket public.tickets;
    v_round public.rounds;
    v_document public.documents;
    v_ticket_no TEXT;
    v_bs_year INTEGER;
    v_round_no INTEGER;
    v_item JSONB;
    v_source_path TEXT;
BEGIN
    IF NOT public.is_active_staff() OR p_submitted_by IS DISTINCT FROM auth.uid() THEN
        RAISE EXCEPTION 'Active staff submitter must match the signed-in user';
    END IF;
    IF NOT public.has_client_access(p_client_id) THEN
        RAISE EXCEPTION 'Access denied for the selected client';
    END IF;
    IF p_gate IS NULL
       OR p_gate NOT IN ('bill', 'vat', 'tds', 'ledger', 'bank', 'payroll', 'itr', 'mail') THEN
        RAISE EXCEPTION 'Unsupported ticket gate';
    END IF;
    IF p_passed IS NULL OR p_needs_verification IS NULL
       OR p_blockers < 0 OR p_majors < 0 OR p_minors < 0 OR p_infos < 0 THEN
        RAISE EXCEPTION 'Check result and non-negative finding counts are required';
    END IF;
    IF p_passed AND (p_needs_verification OR p_blockers > 0 OR p_majors > 0) THEN
        RAISE EXCEPTION 'A passing result cannot contain blockers or major findings';
    END IF;
    IF p_date_bs IS NULL OR p_date_bs !~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$' THEN
        RAISE EXCEPTION 'A valid BS date is required';
    END IF;
    IF jsonb_typeof(COALESCE(p_findings, '[]'::JSONB)) <> 'array'
       OR jsonb_typeof(COALESCE(p_ocr_pages, '[]'::JSONB)) <> 'array'
       OR jsonb_typeof(COALESCE(p_extracted_fields, '[]'::JSONB)) <> 'array'
       OR p_source_document IS NULL OR jsonb_typeof(p_source_document) <> 'object'
       OR p_submission_data IS NULL OR jsonb_typeof(p_submission_data) <> 'object' THEN
        RAISE EXCEPTION 'Source, submission, findings, and evidence have invalid shapes';
    END IF;
    v_source_path := p_source_document->>'storage_path';
    IF v_source_path IS NULL
       OR split_part(v_source_path, '/', 1) <> p_client_id::TEXT
       OR split_part(v_source_path, '/', 2) <> auth.uid()::TEXT
       OR NOT EXISTS (
           SELECT 1 FROM storage.objects o
            WHERE o.bucket_id = 'auditro-source-documents' AND o.name = v_source_path
       ) THEN
        RAISE EXCEPTION 'Uploaded source file is missing or outside the selected client';
    END IF;
    IF (p_source_document->>'size_bytes')::INTEGER <= 0
       OR (p_source_document->>'size_bytes')::INTEGER > 52428800
       OR length(COALESCE(p_source_document->>'sha256', '')) <> 64 THEN
        RAISE EXCEPTION 'Source metadata is invalid';
    END IF;

    IF p_ticket_id IS NULL THEN
        v_bs_year := split_part(p_date_bs, '-', 1)::INTEGER;
        v_ticket_no := public.next_ticket_no(v_bs_year);
        INSERT INTO public.tickets (
            ticket_no, gate, origin, client_id, submitter_id, status,
            current_round, rule_set_version
        ) VALUES (
            v_ticket_no, p_gate,
            CASE WHEN NULLIF(p_source_document->>'drive_file_id', '') IS NULL
                 THEN 'desktop' ELSE 'drive' END,
            p_client_id, auth.uid(),
            CASE WHEN p_needs_verification THEN 'NeedsVerification'
                 WHEN p_passed THEN 'ReadyForApproval' ELSE 'Failed' END,
            1, p_rule_set_version
        ) RETURNING * INTO v_ticket;
        v_round_no := 1;
    ELSE
        SELECT * INTO v_ticket FROM public.tickets WHERE id = p_ticket_id FOR UPDATE;
        IF v_ticket.id IS NULL OR v_ticket.client_id IS DISTINCT FROM p_client_id
           OR v_ticket.gate IS DISTINCT FROM p_gate THEN
            RAISE EXCEPTION 'Ticket scope does not match the submitted source';
        END IF;
        IF v_ticket.status IN ('Approved', 'Released', 'Cancelled') THEN
            RAISE EXCEPTION 'Finalized tickets cannot receive another round';
        END IF;
        IF v_ticket.submitter_id IS DISTINCT FROM auth.uid()
           AND public.current_staff_role() NOT IN ('senior', 'manager', 'partner', 'admin') THEN
            RAISE EXCEPTION 'Only the submitter or an authorized reviewer can resubmit';
        END IF;
        v_round_no := v_ticket.current_round + 1;
    END IF;

    INSERT INTO public.rounds (
        ticket_id, round_no, submitted_by, rule_set_version, result,
        blockers, majors, minors, infos, checked_at
    ) VALUES (
        v_ticket.id, v_round_no, auth.uid(), p_rule_set_version,
        CASE WHEN p_passed THEN 'passed' ELSE 'failed' END,
        p_blockers, p_majors, p_minors, p_infos, now()
    ) RETURNING * INTO v_round;

    IF p_ticket_id IS NOT NULL THEN
        UPDATE public.tickets
           SET current_round = v_round_no,
               rule_set_version = p_rule_set_version,
               status = CASE
                   WHEN p_needs_verification THEN 'NeedsVerification'
                   WHEN p_passed THEN 'ReadyForApproval'
                   ELSE 'Failed'
               END,
               updated_at = now()
         WHERE id = v_ticket.id
         RETURNING * INTO v_ticket;
    END IF;

    INSERT INTO public.documents (
        round_id, drive_file_id, drive_revision_id, drive_md5, sha256,
        filename, mime, size_bytes, pages, capture_type, storage_path
    ) VALUES (
        v_round.id,
        NULLIF(p_source_document->>'drive_file_id', ''),
        NULLIF(p_source_document->>'drive_revision_id', ''),
        NULLIF(p_source_document->>'drive_md5', ''),
        p_source_document->>'sha256',
        p_source_document->>'filename',
        p_source_document->>'mime',
        (p_source_document->>'size_bytes')::INTEGER,
        GREATEST(1, (p_source_document->>'pages')::INTEGER),
        p_source_document->>'capture_type',
        v_source_path
    ) RETURNING * INTO v_document;

    INSERT INTO public.submissions (round_id, gate, data, source_file_id)
    VALUES (v_round.id, p_gate, p_submission_data, v_document.id);

    FOR v_item IN SELECT value FROM jsonb_array_elements(COALESCE(p_ocr_pages, '[]'::JSONB))
    LOOP
        INSERT INTO public.ocr_pages (
            document_id, page_no, width, height, mean_conf, text, words, image_path
        ) VALUES (
            v_document.id,
            GREATEST(1, (v_item->>'page_no')::INTEGER),
            GREATEST(0, COALESCE((v_item->>'width')::INTEGER, 0)),
            GREATEST(0, COALESCE((v_item->>'height')::INTEGER, 0)),
            LEAST(1, GREATEST(0, COALESCE((v_item->>'mean_conf')::NUMERIC, 0))),
            COALESCE(v_item->>'text', ''),
            COALESCE(v_item->'words', '[]'::JSONB),
            NULLIF(v_item->>'image_path', '')
        );
    END LOOP;

    FOR v_item IN SELECT value FROM jsonb_array_elements(COALESCE(p_extracted_fields, '[]'::JSONB))
    LOOP
        INSERT INTO public.extracted_fields (
            round_id, document_id, field, value_raw, value_ocr, value_final,
            page_no, bbox, method, ocr_conf, confidence, status,
            verified_by, verified_at
        ) VALUES (
            v_round.id, v_document.id, v_item->>'field',
            NULLIF(v_item->>'value_raw', ''),
            NULLIF(v_item->>'value_ocr', ''),
            NULLIF(v_item->>'value_final', ''),
            NULLIF(v_item->>'page_no', '')::INTEGER,
            NULLIF(v_item->'bbox', 'null'::JSONB),
            COALESCE(NULLIF(v_item->>'method', ''), 'template'),
            NULLIF(v_item->>'ocr_conf', '')::NUMERIC,
            COALESCE(NULLIF(v_item->>'confidence', '')::NUMERIC, 1),
            COALESCE(NULLIF(v_item->>'status', ''), 'unverified'),
            CASE WHEN v_item->>'status' IN ('verified', 'corrected') THEN auth.uid() END,
            CASE WHEN v_item->>'status' IN ('verified', 'corrected') THEN now() END
        );
    END LOOP;

    FOR v_item IN SELECT value FROM jsonb_array_elements(COALESCE(p_findings, '[]'::JSONB))
    LOOP
        INSERT INTO public.findings (
            round_id, rule_id, severity, message, fix_hint, location,
            wiki_ref, status_vs_previous, details
        ) VALUES (
            v_round.id, v_item->>'rule_id', v_item->>'severity', v_item->>'message',
            NULLIF(v_item->>'fix_hint', ''), NULLIF(v_item->'location', 'null'::JSONB),
            NULLIF(v_item->>'wiki_ref', ''),
            COALESCE(v_item->>'status_vs_previous', 'new'),
            jsonb_strip_nulls(jsonb_build_object(
                'references', v_item->'references',
                'evidence_confidence', v_item->'evidence_confidence'
            ))
        );
    END LOOP;

    PERFORM public._log_activity(
        CASE WHEN p_ticket_id IS NULL THEN 'ticket.submitted' ELSE 'ticket.resubmitted' END,
        'ticket', v_ticket.ticket_no, v_ticket.client_id,
        CASE WHEN p_ticket_id IS NULL
             THEN format('Submitted %s with source evidence', v_ticket.ticket_no)
             ELSE format('Added round %s to %s', v_round_no, v_ticket.ticket_no)
        END
    );
    RETURN v_ticket;
END;
$$;

REVOKE ALL ON FUNCTION public.submit_check_result_with_source(
    UUID, UUID, TEXT, TEXT, TEXT, BOOLEAN, BOOLEAN, INTEGER, INTEGER, INTEGER, INTEGER,
    JSONB, JSONB, JSONB, JSONB, JSONB, UUID
) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.submit_check_result_with_source(
    UUID, UUID, TEXT, TEXT, TEXT, BOOLEAN, BOOLEAN, INTEGER, INTEGER, INTEGER, INTEGER,
    JSONB, JSONB, JSONB, JSONB, JSONB, UUID
) TO authenticated;
