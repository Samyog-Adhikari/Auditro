# DRIVE_INTEGRATION: Google Drive as Document Store (Desktop `.exe` + Optional `n8n`)

Version 0.3 | Used by: `ARCHITECTURE.md`, `TRD.md`, `OCR_PIPELINE.md`

## 1. Purpose

Client documents and historical records live in a Google Workspace **Shared Drive**. **Auditro `.exe`** reads/uploads files using the signed-in staff member's own Google OAuth permissions, and optional single-PC **`n8n`** watches `Inbox/` folders 24/7 — ensuring nobody ever accesses a client file they could not open in Drive themselves.

## 2. Folder Structure

```text
Shared Drive: Firm Clients
  <ClientCode> - <Client Name>/
    Inbox/
      bill/  vat/  tds/  ledger/  bank/  payroll/  itr/  mail/
    GateOutput/                      (O2-O6 PDFs, XLSX, certificates)
    Approved/                        (final approved documents)
    Archive/                         (historic documents for backfill)
```

`clients` in Supabase stores `drive_folder_id` and subfolder IDs. Always reference by ID, never by name.

## 3. Authentication & Secret Safety (Critical for `.exe`)

| Path | How it authenticates | Where secrets live |
|---|---|---|
| **Staff laptop (`auditro.exe`)** | **Per-user Google OAuth 2.0 PKCE** via system browser (`drive.file` / `drive.readonly` scopes) | User's refresh token stored in Windows Credential Manager (`keyring`). **Zero Service Account key inside `.exe`!** |
| **Optional 1-PC `n8n` automation** | Google Service Account / Workspace Admin OAuth inside `n8n` | Only inside the single `n8n` PC's credential vault — never distributed to laptops |

- Because each staff member authenticates as **themselves** in `auditro.exe`, Google Drive's own ACL enforces read/write permissions automatically.

## 4. Access Control Rules

| ID | Rule |
|---|---|
| AC-1 | Deny by default: no file fetch or upload if the user lacks Drive access to the client folder |
| AC-2 | Mirror client team membership in Supabase `client_members` so ticket data/attachments stay restricted while `daily_tasks` slot + owner name stay visible to prevent duplicate work |
| AC-3 | Never create public share links or share externally |
| AC-4 | Shared Drive disables external sharing and link sharing |
| AC-5 | Offboarding: disable Google account + set `profiles.is_active = false` in Supabase (blocks all RLS immediately) |
| AC-6 | Approvers must have access to the client folder before approving |
| AC-7 | Drive checks, downloads, uploads, revision checks, and denied/unavailable attempts are logged through the authenticated RPC in `drive_access_log` and `activity_log` |
| AC-8 | Cross-client reads never occur inside one ticket; history queries stay scoped to one client |

## 5. Detecting New Files (Optional `n8n` on 1 PC)

- `n8n` Google Drive Trigger polls `Inbox/<gate>/` folders every 30–60 seconds (no inbound ports/webhooks needed on office internet).
- **Settling:** wait ~20 seconds before processing large uploads.
- **Ignore Gate outputs** stamped with `appProperties.gate_source = "gate"`.
- **Mark picked-up files** with `appProperties.gate_ticket` so nothing is processed twice.
- Create/update the Supabase `tickets` + `documents` rows (and optionally a `daily_tasks` entry) so the submission immediately appears inside authorized `.exe` apps.

## 6. File Pinning & Reproducibility

For every file attached to a round, store: `fileId`, `headRevisionId`, `md5Checksum`, `modifiedTime`, `filename`, and local SHA-256 hash. Ticket Review can check current metadata under the selected client's configured folder and shows a warning if revision or MD5 changed, or if access/metadata is unavailable. The saved source remains pinned in Supabase for review.

## 7. Writing Outputs (`O2`–`O6`)

- Save locally first, then optionally upload generated outputs to the selected client's `GateOutput` child folder. Existing files are never updated or overwritten; Google Drive creates a new file ID. A partial upload retry skips outputs already uploaded in the current Check File result.
- On final approval, optionally copy `O6` Gate Certificate to `Approved/`. Never delete or overwrite existing Drive files.

## 8. Offline / Outage Resilience

- If Google Drive is unreachable, local drag-and-drop checking inside `auditro.exe`, rule evaluation, and local export continue working normally. The user can retry a failed GateOutput upload from Check File; completed output uploads are not repeated.

## 9. M14 Drive Link Gate (local implementation; live validation pending)

### 9.1 Accepted Channels

- **Desktop:** signed-in staff link Google Drive in Settings with per-user OAuth PKCE, then paste a Drive link and choose an accessible client in Check File. The app downloads a supported pinned revision in a background worker and calls the existing `TicketService`. After migration `0019`, ticket submission stores the source document, Drive file/revision/MD5 metadata, OCR pages, extracted fields, and findings through one atomic RPC. Ticket Review can reopen the saved source and append verified or corrected work as a new round; it can also compare the current Drive revision and warn before approval. Check File can upload generated outputs into a private client `GateOutput` folder without overwriting existing files. Migration `0028` records Drive events in `drive_access_log` and `activity_log` through an authenticated RPC.
- **Email:** for the current phase, the subject is `#bill client:<CODE>` and the plain-text body contains exactly one Google Drive link. The n8n Gmail workflow checks the first `Authentication-Results` header from Gmail, requires the company sender domain, a DMARC pass for that domain, and matching passing SPF or DKIM identity. It inserts one idempotent `intake_requests` row and binds the RFC/Gmail message and thread IDs. A headless Python worker on the single automation PC performs file validation and the gate check. A separate n8n outbox workflow sends the saved reply through Gmail Thread Reply.
- Both paths use the shared input safety, OCR/extraction, client service context, and deterministic `#bill` rules. The desktop path uses the signed-in user's Drive OAuth token; the headless worker uses its protected automation credential. Both persist private source evidence, and the worker also persists OCR page and extracted-field evidence through the request-bound transaction. OCR verification and senior approval are separate steps. n8n is orchestration and mail delivery only; it does not execute shell commands or run rules.

### 9.2 Required Authorization Checks

1. Accept only `drive.google.com` and `docs.google.com` link forms that resolve to a file ID. Reject arbitrary URL hosts, folders, public-only links, and unresolved shortcuts.
2. For email, verify trusted company mailbox authentication results and match the normalized sender exactly to one active `profiles.email` / `profiles.google_email`. Never trust an unauthenticated `From` string by itself.
3. Resolve `client:<CODE>` to one active `clients` record and require `client_members` access for the sender. In the app, use the signed-in profile and the same client membership check.
4. Fetch Drive metadata and ensure the file's parent chain is inside that client's configured Shared Drive folder. Pin file ID, head revision, MD5, modified time, filename, MIME, and local SHA-256. A mismatch is a `wrong_client` failure and cannot be bypassed by editing the email subject.
5. If extracted invoice/customer identity conflicts with the selected client, hold for deterministic rule/verification handling or return a generic wrong-client response. Do not reveal the expected client, PAN, or private folder in the email.
6. Verify active status and authorization again before download, persistence, response, and approval. Keep service-role and Google service credentials on the automation PC only.

### 9.3 Idempotency and Responses

- A unique request key uses channel identity plus normalized Drive file/revision and request context. Email `message_id` is unique. A lease-based worker claim permits retry after interruption without making duplicate tickets or rounds.
- Gmail message and thread IDs are bound once by a service-only RPC. The reply outbox claims completed email requests under a separate lease. Each result reply contains a stable request reference; if Gmail accepted a send but n8n failed before recording it, the next run fetches the original thread, finds that reference, and records the existing Gmail message instead of sending another reply.
- Corrected files make a new round on the same non-final ticket. Approved/released tickets reject resubmission. `NeedsVerification` opens the existing verification flow; pass does not equal approval.
- Reply codes cover invalid link, no access, inactive/unknown staff, wrong client/folder, unsupported file, unsafe/corrupt source, needs verification, findings, and worker failure. The response contains only safe next steps and the ticket reference.
- Authenticated malformed requests receive a short correction in their original thread. A Gmail-ID marker prevents a correction reply from being duplicated after a retry. Unauthenticated messages are marked read without a reply to prevent backscatter to forged sender addresses.
- On user-authenticated app input, findings appear in the desktop review context. No public link is created, no source bytes are copied into email, and all reads/denials are auditable.
- Local implementation status: migrations `0010`–`0028`, worker code, Gmail workflow JSON, per-user desktop OAuth PKCE, pasted-link UI, shared multi-format evaluation and released-history rules, desktop/worker source and OCR persistence, persisted Unrouted routing, revision comparison, GateOutput uploads, Drive audit RPC, Ticket Review verification, and local unit/UI tests are present. The SQL has not been run against the owner Supabase project, and n8n is not installed here. Live database, Storage RLS, Google Drive, company-mail authentication, Gmail threading, and Windows supervision checks remain pending. PDF/A conformance and remaining M13/M14 work are open. Drive resolution accepts supported XLSX, PDF, DOCX, and image scans, pins revision metadata, and verifies the downloaded MD5. Use `documents/OPERATIONS.md` for owner test setup.
