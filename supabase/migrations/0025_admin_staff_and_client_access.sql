-- Keep role, account state, and client membership changes behind Admin RPCs.
DROP POLICY IF EXISTS profiles_admin_all ON public.profiles;
DROP POLICY IF EXISTS profiles_select_active ON public.profiles;
CREATE POLICY profiles_select_active ON public.profiles
    FOR SELECT USING (public.is_active_staff() AND is_active);
CREATE POLICY profiles_admin_read ON public.profiles
    FOR SELECT USING (public.current_staff_role() = 'admin');

DROP POLICY IF EXISTS client_members_admin_write ON public.client_members;
CREATE POLICY client_members_admin_read ON public.client_members
    FOR SELECT USING (public.current_staff_role() = 'admin' OR public.is_active_staff());

CREATE OR REPLACE FUNCTION public.admin_update_staff_profile(
    p_user_id UUID,
    p_role TEXT,
    p_can_approve_rules BOOLEAN,
    p_is_active BOOLEAN,
    p_reason TEXT
)
RETURNS public.profiles
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_profile public.profiles;
    v_admin_count INTEGER;
BEGIN
    IF NOT public.is_active_staff() OR public.current_staff_role() <> 'admin' THEN
        RAISE EXCEPTION 'Only an active Admin can update staff access';
    END IF;
    IF p_role NOT IN ('junior', 'senior', 'manager', 'partner', 'admin') THEN
        RAISE EXCEPTION 'Unsupported staff role';
    END IF;
    IF p_can_approve_rules AND p_role NOT IN ('senior', 'manager', 'partner', 'admin') THEN
        RAISE EXCEPTION 'Only senior and Admin roles can approve rules';
    END IF;
    IF length(btrim(COALESCE(p_reason, ''))) < 8 THEN
        RAISE EXCEPTION 'A clear reason is required for staff access changes';
    END IF;

    SELECT * INTO v_profile
      FROM public.profiles
     WHERE id = p_user_id
     FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Staff profile not found';
    END IF;
    IF p_user_id = auth.uid() AND NOT p_is_active THEN
        RAISE EXCEPTION 'Another Admin must deactivate your account';
    END IF;
    IF v_profile.is_active AND NOT p_is_active AND EXISTS (
        SELECT 1 FROM public.daily_tasks dt
         WHERE dt.assigned_to = p_user_id
           AND dt.status NOT IN ('Done', 'Cancelled')
    ) THEN
        RAISE EXCEPTION 'Reassign open tasks with Leave Handover before deactivation';
    END IF;
    IF v_profile.role = 'admin'
       AND v_profile.is_active
       AND (p_role <> 'admin' OR NOT p_is_active) THEN
        SELECT count(*) INTO v_admin_count
          FROM public.profiles
         WHERE role = 'admin' AND is_active;
        IF v_admin_count <= 1 THEN
            RAISE EXCEPTION 'The last active Admin cannot be demoted or deactivated';
        END IF;
    END IF;

    UPDATE public.profiles
       SET role = p_role,
           can_approve_rules = p_can_approve_rules,
           is_active = p_is_active,
           updated_at = now()
     WHERE id = p_user_id
     RETURNING * INTO v_profile;
    PERFORM public._log_activity(
        'staff.access_updated', 'profile', p_user_id::TEXT, NULL,
        'Staff role or active access changed; reason recorded'
    );
    RETURN v_profile;
END;
$$;
REVOKE ALL ON FUNCTION public.admin_update_staff_profile(UUID, TEXT, BOOLEAN, BOOLEAN, TEXT)
    FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.admin_update_staff_profile(UUID, TEXT, BOOLEAN, BOOLEAN, TEXT)
    TO authenticated;

CREATE OR REPLACE FUNCTION public.admin_set_client_file_access(
    p_client_id UUID,
    p_user_id UUID,
    p_can_view_files BOOLEAN
)
RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_client_code TEXT;
BEGIN
    IF NOT public.is_active_staff() OR public.current_staff_role() <> 'admin' THEN
        RAISE EXCEPTION 'Only an active Admin can manage client file access';
    END IF;
    IF p_can_view_files AND NOT EXISTS (
        SELECT 1 FROM public.profiles p WHERE p.id = p_user_id AND p.is_active
    ) THEN
        RAISE EXCEPTION 'Client file access can only be given to active staff';
    END IF;
    SELECT code INTO v_client_code
      FROM public.clients
     WHERE id = p_client_id AND is_active
     FOR UPDATE;
    IF v_client_code IS NULL THEN
        RAISE EXCEPTION 'Active client not found';
    END IF;

    IF p_can_view_files THEN
        INSERT INTO public.client_members (client_id, user_id, can_view_files)
        VALUES (p_client_id, p_user_id, TRUE)
        ON CONFLICT (client_id, user_id)
        DO UPDATE SET can_view_files = TRUE;
    ELSE
        DELETE FROM public.client_members
         WHERE client_id = p_client_id AND user_id = p_user_id;
    END IF;
    PERFORM public._log_activity(
        CASE WHEN p_can_view_files THEN 'client.access_granted' ELSE 'client.access_revoked' END,
        'client_member', p_user_id::TEXT, p_client_id,
        CASE WHEN p_can_view_files
             THEN 'Client file access granted to one staff member'
             ELSE 'Client file access revoked from one staff member' END
    );
    RETURN p_can_view_files;
END;
$$;
REVOKE ALL ON FUNCTION public.admin_set_client_file_access(UUID, UUID, BOOLEAN)
    FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.admin_set_client_file_access(UUID, UUID, BOOLEAN)
    TO authenticated;
