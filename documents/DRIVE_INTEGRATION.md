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
| AC-7 | Every Drive read, upload, and denied attempt is logged in `drive_access_log` and `activity_log` |
| AC-8 | Cross-client reads never occur inside one ticket; history queries stay scoped to one client |

## 5. Detecting New Files (Optional `n8n` on 1 PC)

- `n8n` Google Drive Trigger polls `Inbox/<gate>/` folders every 30–60 seconds (no inbound ports/webhooks needed on office internet).
- **Settling:** wait ~20 seconds before processing large uploads.
- **Ignore Gate outputs** stamped with `appProperties.gate_source = "gate"`.
- **Mark picked-up files** with `appProperties.gate_ticket` so nothing is processed twice.
- Create/update the Supabase `tickets` + `documents` rows (and optionally a `daily_tasks` entry) so the submission immediately appears inside authorized `.exe` apps.

## 6. File Pinning & Reproducibility

For every file attached to a round, store: `fileId`, `headRevisionId`, `md5Checksum`, `modifiedTime`, `filename`, and local SHA-256 hash. If edited/deleted in Drive later, the desktop UI shows **"Source changed since review"**.

## 7. Writing Outputs (`O2`–`O6`)

- Save locally first (user-chosen output folder or `%LOCALAPPDATA%\Auditro\outputs\`), then optionally upload to `<ClientCode>/GateOutput/<ticket>/round-<n>/` named `<ticket>_R<round>_<type>.<ext>`.
- On final approval, optionally copy `O6` Gate Certificate to `Approved/`. Never delete or overwrite existing Drive files.

## 8. Offline / Outage Resilience

- If Google Drive is unreachable, local drag-and-drop checking inside `auditro.exe`, rule evaluation, and PDF/XLSX export continue working normally. Uploads queue or retry when the user clicks **Retry Drive Upload**.
