import { createClient } from "https://esm.sh/@supabase/supabase-js@2";

const corsHeaders = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "authorization, apikey, content-type, x-client-info",
  "Access-Control-Allow-Methods": "POST, OPTIONS",
};

function response(status: number, body: Record<string, unknown>): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { ...corsHeaders, "Content-Type": "application/json" },
  });
}

Deno.serve(async (request: Request) => {
  if (request.method === "OPTIONS") return new Response("ok", { headers: corsHeaders });
  if (request.method !== "POST") return response(405, { error: "Method not allowed" });

  const authorization = request.headers.get("Authorization");
  const projectUrl = Deno.env.get("SUPABASE_URL");
  const anonKey = Deno.env.get("SUPABASE_ANON_KEY");
  const serviceRoleKey = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY");
  const companyDomain = (Deno.env.get("AUDITOR_COMPANY_EMAIL_DOMAIN") ?? "")
    .trim()
    .replace(/^@/, "")
    .toLowerCase();
  if (!authorization || !projectUrl || !anonKey || !serviceRoleKey || !companyDomain) {
    return response(503, { error: "Staff invitation is not configured" });
  }

  let input: unknown;
  try {
    input = await request.json();
  } catch {
    return response(400, { error: "Invalid invitation request" });
  }
  if (typeof input !== "object" || input === null) {
    return response(400, { error: "Invalid invitation request" });
  }
  const payload = input as Record<string, unknown>;
  const email = typeof payload.email === "string" ? payload.email.trim().toLowerCase() : "";
  const fullName = typeof payload.full_name === "string" ? payload.full_name.trim() : "";
  if (
    !email.endsWith(`@${companyDomain}`) ||
    email.length > 254 ||
    fullName.length < 2 ||
    fullName.length > 100
  ) {
    return response(400, { error: "Enter a company email and a valid staff name" });
  }

  const caller = createClient(projectUrl, anonKey, {
    global: { headers: { Authorization: authorization } },
    auth: { autoRefreshToken: false, persistSession: false },
  });
  const admin = createClient(projectUrl, serviceRoleKey, {
    auth: { autoRefreshToken: false, persistSession: false },
  });
  const { data: authData, error: authError } = await caller.auth.getUser();
  if (authError || !authData.user) return response(401, { error: "Sign in again to continue" });

  const { data: actor, error: actorError } = await admin
    .from("profiles")
    .select("id,full_name,role,is_active")
    .eq("id", authData.user.id)
    .maybeSingle();
  if (actorError || !actor || !actor.is_active || actor.role !== "admin") {
    return response(403, { error: "Only an active Admin can invite staff" });
  }
  const { data: existing } = await admin
    .from("profiles")
    .select("id")
    .eq("email", email)
    .maybeSingle();
  if (existing) return response(409, { error: "A staff profile already uses this email" });

  const { data: invited, error: inviteError } = await admin.auth.admin.inviteUserByEmail(email, {
    data: { full_name: fullName },
  });
  if (inviteError || !invited.user) {
    return response(400, { error: "Supabase could not send the staff invitation" });
  }
  const profile = {
    id: invited.user.id,
    email,
    google_email: email,
    full_name: fullName,
    role: "junior",
    can_approve_rules: false,
    is_active: true,
  };
  const { error: profileError } = await admin.from("profiles").insert(profile);
  if (profileError) {
    await admin.auth.admin.deleteUser(invited.user.id);
    return response(409, { error: "The staff profile could not be created" });
  }
  await admin.from("activity_log").insert({
    actor_id: authData.user.id,
    actor_name: String(actor.full_name ?? "Admin"),
    action: "staff.invited",
    entity_type: "profile",
    entity_id: invited.user.id,
    summary: "Company staff invited with default junior access",
    app_version: "0.3.0",
  });
  return response(201, { created: true, role: "junior" });
});
