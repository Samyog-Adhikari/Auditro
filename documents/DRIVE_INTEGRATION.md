# DRIVE_INTEGRATION: Google Drive as Document Store, with Access Control

Version 0.2 | Used by: `ARCHITECTURE.md` (drive module), `TRD.md`, `OCR_PIPELINE.md`

## 1. Purpose

Client files and past data live in Google Drive. The Gate reads submissions and history from Drive, writes outputs back to Drive, and must never let a user reach a client file they could not open in Drive themselves.

**Principle change to confirm:** the earlier plan kept all client data on the office server. With Drive as the store, source documents stay in Google Workspace, and the Gate server holds only temporary working copies plus extracted data and findings in its own database. Partners must accept this, and the Google Workspace agreement and sharing settings become part of the firm's data protection posture.

## 2. Prerequisites

- Google Workspace (not personal Gmail) with admin access. Domain-wide delegation and Shared Drives need it.
- One **Shared Drive** for client work, so files belong to the firm and not to individuals.
- Every staff member has a Workspace account. Dashboard login uses Google sign-in restricted to the firm domain.
- A Google Cloud project with the Drive API enabled, and one **service account** for the Gate.

## 3. Folder structure

```
Shared Drive: Firm Clients
  <ClientCode> - <Client Name>/
    Inbox/
      bill/  vat/  tds/  ledger/  bank/  payroll/  itr/  mail/   (drop files here)
    GateOutput/                      (reports, extracted data, certificates)
    Approved/                        (final approved documents)
    Archive/                         (historic documents, read for history)
```

The `clients` table stores `drive_folder_id` for each client and the IDs of its subfolders. Folder names are for humans; the Gate always uses IDs.

## 4. Who can do what

| Actor | How access is controlled |
|-------|--------------------------|
| Staff member | Google Drive permissions on the client folder (typically via a Google Group per client team) |
| Gate dashboard user | Must be signed in with Google **and** must have Drive access to the client folder. Checked on every file or ticket view |
| Gate service account | Reader on client folders and Archive, Contributor on `Inbox` and `GateOutput` only. Cannot delete, cannot share |
| Admin | Manages the Shared Drive and groups. No special bypass in the Gate |

Drive remains the single source of truth for who may see a client's files. The Gate does not keep a competing permission list for documents.

## 5. Authentication design

Two supported patterns. Recommended is A.

**A. Service account with domain-wide delegation (DWD), acting as the user for reads.**
- To fetch a file for a submission, the Gate impersonates the submitter with the read-only scope. If the user cannot open the file in Drive, the API fails and the ticket is rejected. Drive's own rules do the enforcement.
- Writes of outputs use the service account itself (no impersonation), limited by its Contributor role on `GateOutput` and `Inbox`.
- DWD is powerful. Grant only the scopes needed (`drive.readonly` for impersonated reads, `drive` for the service account's own writes), restrict in the Admin Console, and log every impersonated call.

**B. Per-user OAuth consent** (if DWD is not allowed). Each user links their Google account to the Gate once. Tokens are stored encrypted. More friction, no admin delegation.

Credentials: the service account key is a Docker secret, also stored in the Vaultwarden vault, rotated at least yearly, with an expiry alert (see `OPERATIONS.md`).

## 6. Access control rules

| ID | Rule |
|----|------|
| AC-1 | Deny by default. A ticket is created only if the submitter can read the client folder and the files |
| AC-2 | Check access at intake, at file fetch, at every dashboard view of a file or output, and before any output is written |
| AC-3 | Cache access decisions for at most 5 minutes |
| AC-4 | The submitter must exist in the `users` table, be active, and have a matching Google email |
| AC-5 | The service account cannot read folders it was not added to. New clients are added to the Gate by adding it to that folder |
| AC-6 | Approvers must also have access to the client folder. A manager without Drive access cannot approve |
| AC-7 | Outputs inherit the folder permissions. The Gate never creates share links and never shares to external addresses |
| AC-8 | The Shared Drive disables external sharing and link sharing |
| AC-9 | Offboarding: disabling the Google account removes dashboard login and Drive access together. The Gate also marks the user inactive within one poll cycle of a directory sync, or manually the same day |
| AC-10 | Every Drive read, write, impersonation and denied attempt is written to the audit log with file ID, actor, ticket and result |
| AC-11 | Cross-client reads are never allowed in one ticket. History queries are scoped to one client |
| AC-12 | Role in the Gate (junior, senior, manager, partner) never overrides Drive access. Role grants actions, Drive grants visibility |

## 7. Detecting new files (24/7, no inbound ports)

The server is not exposed to the internet, so Drive push notifications (webhooks) are not used. The Gate polls:

- `changes.list` with a persisted `startPageToken`, every 30 seconds (configurable), for the Shared Drive.
- Filter to files whose parent is an `Inbox/<gate>` folder.
- **Settling:** wait until size and modified time are unchanged for 20 seconds before processing, so half-uploaded files are not read.
- **Ignore Gate-created files** (marked with `appProperties.gate_source = "gate"`).
- **Mark picked-up files** with `appProperties` `gate_ticket` so nothing is processed twice.
- The page token is stored in the database after each processed page. After downtime, polling resumes from the last token, so nothing is missed.

## 8. How a Drive submission is formed

- A file dropped into `Inbox/bill/` is one submission for the bill gate.
- A **subfolder** inside `Inbox/bill/` is one submission containing all files in it (for example an invoice PDF plus supporting images).
- Submitter = file owner or last modifying user (checked against allowed users).
- Resubmission: drop the corrected file into the same subfolder or name it with the ticket number (`QG-2083-0142 corrected.pdf`). The ticket number prefix links it to the ticket and starts the next round.
- Files in `Inbox/` without a gate subfolder go to the Unrouted queue.
- The reply goes by email to the submitter, and a Drive comment or `GateOutput` report is also created.

## 9. File pinning and reproducibility

For each file used in a round the Gate stores: `fileId`, `headRevisionId`, `md5Checksum`, `modifiedTime`, name, and its own SHA-256 of the working copy. Google-native files are exported and the export is hashed. If the Drive file is later edited or deleted, the round remains reproducible from the pinned data, and the dashboard shows "source changed since review".

## 10. Writing outputs

- Location: `<ClientCode>/GateOutput/<ticket>/round-<n>/`.
- Files per `OCR_PIPELINE.md` Section 11, named `<ticket>_R<round>_<type>.<ext>`.
- The final certificate is also copied to `Approved/` when the ticket is approved and the senior chooses to file the approved document there (never automatic move of the original).
- The Gate never deletes or overwrites Drive files. Output files get new versions, not replacements.

## 11. History reads

Documents in `Approved/` and `Archive/` are read-only inputs to history (see `HISTORY_REFERENCE.md`). A backfill job processes them through the same OCR and extraction pipeline, tagged `legacy-unverified`, and an incremental job picks up new approved files.

## 12. Quotas and resilience

- Exponential backoff with jitter on 403 (rate limit), 429 and 5xx.
- Batch requests where possible, request only needed `fields`.
- If Google is unreachable: email intake still works, Drive-origin tickets wait in a retry queue, the dashboard shows a banner, and the admin gets an alert after 10 minutes.
- If the service account key expires or is revoked: alert immediately, all Drive operations pause safely.

## 13. Data on the Gate server

| Data | Where | Retention |
|------|-------|-----------|
| Working copies of files | Encrypted volume | Deleted 7 days after ticket closes (configurable) |
| OCR text, extracted fields, findings, approvals | PostgreSQL | Per firm retention policy (default 7 years) |
| Source of truth documents | Google Drive | Per firm policy |

Disk encryption (LUKS) on the server. PAN and bank numbers may additionally use field-level encryption. Decide with partners whether OCR text of full documents is kept or only extracted fields.

## 14. Admin setup checklist

1. Create the Shared Drive and the client folder template.
2. Create Google Groups per client team and grant them folder access.
3. Create the Google Cloud project, enable Drive API, create the service account.
4. Add the service account to client folders with the roles in Section 4.
5. Configure domain-wide delegation with the minimum scopes (pattern A).
6. Disable external and link sharing on the Shared Drive.
7. Store the key in Docker secrets and Vaultwarden. Set a rotation reminder.
8. Configure Google sign-in for the dashboard, restricted to the firm domain.
9. Run the access test script: a user without access must be denied at every checkpoint.

## 15. Risks

| Risk | Mitigation |
|------|------------|
| DWD abuse or key leak | Minimal scopes, secret storage, audit of impersonation, rotation, alerts on unusual volume |
| Wrong folder permissions | Group-based access, quarterly access review report from the Gate |
| Users edit a file after review | Pinned revisions, "source changed" warning |
| Drive outage or quota limit | Retry queue, email intake continues, banner and alert |
| Staff keep using local copies | Policy and training; Gate only accepts Drive and email paths |
