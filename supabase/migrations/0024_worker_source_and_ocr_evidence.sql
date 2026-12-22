-- Stage private worker evidence, then attach it inside the existing intake RPC transaction.
ALTER TABLE public.intake_requests
    ADD COLUMN IF NOT EXISTS staged_source_document JSONB;
ALTER TABLE public.intake_requests
    ADD COLUMN IF NOT EXISTS staged_ocr_pages JSONB;
ALTER TABLE public.intake_requests
    ADD COLUMN IF NOT EXISTS staged_extracted_fields JSONB;

CREATE OR REPLACE FUNCTION public.stage_intake_source_evidence(
    p_request_id UUID,
    p_claim_token UUID,
    p_source_document JSONB,
    p_ocr_pages JSONB,
    p_extracted_fields JSONB
)
RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, storage
AS $$
DECLARE
    v_request public.intake_requests;
    v_path TEXT;
BEGIN
    IF auth.role() <> 'service_role' THEN
        RAISE EXCEPTION 'Drive source evidence staging is worker-only';
    END IF;
    IF jsonb_typeof(p_source_document) <> 'object'
       OR jsonb_typeof(COALESCE(p_ocr_pages, '[]'::JSONB)) <> 'array'
       OR jsonb_typeof(COALESCE(p_extracted_fields, '[]'::JSONB)) <> 'array' THEN
        RAISE EXCEPTION 'Worker evidence has an invalid JSON shape';
    END IF;

    SELECT * INTO v_request
      FROM public.intake_requests
     WHERE id = p_request_id
     FOR UPDATE;
    IF NOT FOUND
       OR v_request.status <> 'processing'
       OR v_request.claim_token IS DISTINCT FROM p_claim_token
       OR v_request.lease_until IS NULL
       OR v_request.lease_until <= now() THEN
        RAISE EXCEPTION 'Worker evidence request claim is missing or expired';
    END IF;
    v_path := p_source_document->>'storage_path';
    IF v_request.actor_id IS NULL OR v_request.client_id IS NULL
       OR split_part(v_path, '/', 1) <> v_request.client_id::TEXT
       OR split_part(v_path, '/', 2) <> v_request.actor_id::TEXT
       OR p_source_document->>'drive_file_id' IS DISTINCT FROM v_request.drive_file_id
       OR p_source_document->>'drive_revision_id' IS DISTINCT FROM v_request.file_revision_id
       OR p_source_document->>'drive_md5' IS DISTINCT FROM v_request.file_md5
       OR p_source_document->>'filename' IS DISTINCT FROM v_request.file_name
       OR p_source_document->>'size_bytes' IS DISTINCT FROM v_request.file_size_bytes::TEXT
       OR length(COALESCE(p_source_document->>'sha256', '')) <> 64
       OR NOT EXISTS (
           SELECT 1 FROM storage.objects o
            WHERE o.bucket_id = 'auditro-source-documents' AND o.name = v_path
       ) THEN
        RAISE EXCEPTION 'Worker source evidence does not match pinned Drive metadata';
    END IF;
    IF EXISTS (
        SELECT 1
          FROM jsonb_array_elements(COALESCE(p_ocr_pages, '[]'::JSONB)) page
         WHERE (page->>'image_path') IS NOT NULL
           AND NOT EXISTS (
               SELECT 1 FROM storage.objects o
                WHERE o.bucket_id = 'auditro-source-documents'
                  AND o.name = page->>'image_path'
           )
    ) THEN
        RAISE EXCEPTION 'Worker OCR page image is missing from private storage';
    END IF;

    UPDATE public.intake_requests
       SET staged_source_document = p_source_document,
           staged_ocr_pages = COALESCE(p_ocr_pages, '[]'::JSONB),
           staged_extracted_fields = COALESCE(p_extracted_fields, '[]'::JSONB),
           updated_at = now()
     WHERE id = p_request_id;
    RETURN TRUE;
END;
$$;
REVOKE ALL ON FUNCTION public.stage_intake_source_evidence(
    UUID, UUID, JSONB, JSONB, JSONB
) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.stage_intake_source_evidence(
    UUID, UUID, JSONB, JSONB, JSONB
) TO service_role;

CREATE OR REPLACE FUNCTION public.attach_worker_source_metadata()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, storage
AS $$
DECLARE
    v_evidence JSONB;
BEGIN
    SELECT staged_source_document INTO v_evidence
      FROM public.intake_requests
     WHERE drive_file_id = NEW.drive_file_id
       AND file_revision_id = NEW.drive_revision_id
       AND status = 'processing'
       AND staged_source_document IS NOT NULL
     ORDER BY created_at DESC
     LIMIT 1
     FOR UPDATE;
    IF v_evidence IS NULL THEN
        RETURN NEW;
    END IF;
    IF NEW.sha256 IS DISTINCT FROM v_evidence->>'sha256'
       OR NEW.drive_file_id IS DISTINCT FROM v_evidence->>'drive_file_id'
       OR NEW.drive_revision_id IS DISTINCT FROM v_evidence->>'drive_revision_id' THEN
        RAISE EXCEPTION 'Worker source hash or Drive revision does not match staged evidence';
    END IF;
    NEW.filename := v_evidence->>'filename';
    NEW.mime := v_evidence->>'mime';
    NEW.size_bytes := (v_evidence->>'size_bytes')::INTEGER;
    NEW.pages := GREATEST(1, (v_evidence->>'pages')::INTEGER);
    NEW.capture_type := v_evidence->>'capture_type';
    NEW.storage_path := v_evidence->>'storage_path';
    RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION public.attach_worker_source_metadata()
    FROM PUBLIC, anon, authenticated;
DROP TRIGGER IF EXISTS tr_attach_worker_source_metadata ON public.documents;
CREATE TRIGGER tr_attach_worker_source_metadata
    BEFORE INSERT ON public.documents
    FOR EACH ROW
    EXECUTE FUNCTION public.attach_worker_source_metadata();

CREATE OR REPLACE FUNCTION public.attach_worker_ocr_evidence()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, storage
AS $$
DECLARE
    v_request public.intake_requests;
    v_item JSONB;
BEGIN
    SELECT * INTO v_request
      FROM public.intake_requests
     WHERE drive_file_id = NEW.drive_file_id
       AND file_revision_id = NEW.drive_revision_id
       AND status = 'processing'
       AND staged_source_document->>'storage_path' = NEW.storage_path
     ORDER BY created_at DESC
     LIMIT 1
     FOR UPDATE;
    IF NOT FOUND THEN
        RETURN NEW;
    END IF;

    FOR v_item IN
        SELECT value FROM jsonb_array_elements(COALESCE(v_request.staged_ocr_pages, '[]'::JSONB))
    LOOP
        INSERT INTO public.ocr_pages (
            document_id, page_no, width, height, mean_conf, text, words, image_path
        ) VALUES (
            NEW.id,
            GREATEST(1, COALESCE((v_item->>'page_no')::INTEGER, 1)),
            GREATEST(0, COALESCE((v_item->>'width')::INTEGER, 0)),
            GREATEST(0, COALESCE((v_item->>'height')::INTEGER, 0)),
            LEAST(1, GREATEST(0, COALESCE((v_item->>'mean_conf')::NUMERIC, 0))),
            COALESCE(v_item->>'text', ''),
            COALESCE(v_item->'words', '[]'::JSONB),
            NULLIF(v_item->>'image_path', '')
        );
    END LOOP;

    FOR v_item IN
        SELECT value FROM jsonb_array_elements(
            COALESCE(v_request.staged_extracted_fields, '[]'::JSONB)
        )
    LOOP
        INSERT INTO public.extracted_fields (
            round_id, document_id, field, value_raw, value_ocr, value_final,
            page_no, bbox, method, ocr_conf, confidence, status,
            verified_by, verified_at
        ) VALUES (
            NEW.round_id, NEW.id, v_item->>'field',
            NULLIF(v_item->>'value_raw', ''),
            NULLIF(v_item->>'value_ocr', ''),
            NULLIF(v_item->>'value_final', ''),
            NULLIF(v_item->>'page_no', '')::INTEGER,
            NULLIF(v_item->'bbox', 'null'::JSONB),
            COALESCE(NULLIF(v_item->>'method', ''), 'tesseract5'),
            NULLIF(v_item->>'ocr_conf', '')::NUMERIC,
            COALESCE(NULLIF(v_item->>'confidence', '')::NUMERIC, 1),
            COALESCE(NULLIF(v_item->>'status', ''), 'unverified'),
            CASE WHEN v_item->>'status' IN ('verified', 'corrected') THEN v_request.actor_id END,
            CASE WHEN v_item->>'status' IN ('verified', 'corrected') THEN now() END
        );
    END LOOP;
    RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION public.attach_worker_ocr_evidence()
    FROM PUBLIC, anon, authenticated;
DROP TRIGGER IF EXISTS tr_attach_worker_ocr_evidence ON public.documents;
CREATE TRIGGER tr_attach_worker_ocr_evidence
    AFTER INSERT ON public.documents
    FOR EACH ROW
    EXECUTE FUNCTION public.attach_worker_ocr_evidence();

CREATE OR REPLACE FUNCTION public.clear_worker_source_evidence_stage()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    IF OLD.status = 'processing' AND NEW.status <> 'processing' THEN
        NEW.staged_source_document := NULL;
        NEW.staged_ocr_pages := NULL;
        NEW.staged_extracted_fields := NULL;
    END IF;
    RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION public.clear_worker_source_evidence_stage()
    FROM PUBLIC, anon, authenticated;
DROP TRIGGER IF EXISTS tr_clear_worker_source_evidence_stage ON public.intake_requests;
CREATE TRIGGER tr_clear_worker_source_evidence_stage
    BEFORE UPDATE OF status ON public.intake_requests
    FOR EACH ROW
    EXECUTE FUNCTION public.clear_worker_source_evidence_stage();
