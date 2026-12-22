-- Audit client and service catalogue mutations without recording client data.
CREATE OR REPLACE FUNCTION public.log_client_catalog_change()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_action TEXT;
    v_entity_id TEXT;
    v_client_id UUID;
    v_changed_fields JSONB;
BEGIN
    IF TG_TABLE_NAME = 'clients' THEN
        v_entity_id := NEW.id::TEXT;
        v_client_id := NEW.id;
        IF TG_OP = 'INSERT' THEN
            v_action := 'client.created';
            v_changed_fields := jsonb_build_array('created');
        ELSE
            v_action := 'client.updated';
            SELECT COALESCE(jsonb_agg(new_col.key ORDER BY new_col.key), '[]'::jsonb)
              INTO v_changed_fields
              FROM jsonb_each(to_jsonb(NEW)) AS new_col(key, value)
              JOIN jsonb_each(to_jsonb(OLD)) AS old_col USING (key)
             WHERE new_col.value IS DISTINCT FROM old_col.value
               AND new_col.key NOT IN ('created_at', 'updated_at');
        END IF;
    ELSE
        v_entity_id := NEW.id::TEXT;
        v_client_id := NEW.client_id;
        IF TG_OP = 'INSERT' THEN
            v_action := 'client_service.created';
            v_changed_fields := jsonb_build_array('created');
        ELSE
            v_action := 'client_service.updated';
            SELECT COALESCE(jsonb_agg(new_col.key ORDER BY new_col.key), '[]'::jsonb)
              INTO v_changed_fields
              FROM jsonb_each(to_jsonb(NEW)) AS new_col(key, value)
              JOIN jsonb_each(to_jsonb(OLD)) AS old_col USING (key)
             WHERE new_col.value IS DISTINCT FROM old_col.value
               AND new_col.key NOT IN ('created_at', 'updated_at');
        END IF;
    END IF;

    PERFORM public._log_activity(
        v_action,
        CASE WHEN TG_TABLE_NAME = 'clients' THEN 'client' ELSE 'client_service' END,
        v_entity_id,
        v_client_id,
        CASE WHEN TG_OP = 'INSERT' THEN 'Catalogue record created'
             ELSE 'Catalogue record updated' END,
        NULL,
        jsonb_build_object('changed_fields', COALESCE(v_changed_fields, '[]'::jsonb))
    );
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS tr_clients_activity ON public.clients;
CREATE TRIGGER tr_clients_activity
    AFTER INSERT OR UPDATE ON public.clients
    FOR EACH ROW EXECUTE FUNCTION public.log_client_catalog_change();

DROP TRIGGER IF EXISTS tr_client_services_activity ON public.client_services;
CREATE TRIGGER tr_client_services_activity
    AFTER INSERT OR UPDATE ON public.client_services
    FOR EACH ROW EXECUTE FUNCTION public.log_client_catalog_change();
