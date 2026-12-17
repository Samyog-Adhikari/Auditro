# PRD: Quality Review Gate

Version 0.2 | Status: Draft | Owner: Partner (product), Senior (rules)

## 1. Problem

Junior staff prepare bills, returns and ledgers. Errors (wrong VAT, missing PAN, skipped invoice numbers, vague descriptions) reach seniors or, worse, clients and the tax office. Seniors spend time on repeat mistakes, feedback is inconsistent and not recorded, and juniors do not learn the rules systematically.

## 2. Vision

Every piece of work passes an automatic, consistent checkpoint before a human senior sees it. The junior gets precise, rule-referenced feedback by email within minutes, fixes it, and resubmits. Seniors only review work that has already passed the mechanical checks.

## 3. Goals

- G1: Catch mechanical and compliance errors automatically before senior review.
- G2: Give feedback inside the email thread, with no new tool needed for juniors.
- G3: Enforce a clear chain: junior, gate, senior, manager or partner, release.
- G4: Keep a full audit trail per client and per task.
- G5: Make rules owned and editable by seniors without code changes.
- G6: Run on the firm's own server with no generative AI and no files or text sent to any AI or OCR vendor.
- G7: Accept any common file type (PDF, scan, photo, Excel, Word, Google Docs) and turn it into checkable data with OCR where needed.
- G8: Review every submission against the client's approved history, not only against static rules.
- G9: Use Google Drive as the document store with Drive's own access control, so no one reviews a file they could not open.
- G10: Run 24/7 with no lost submissions during outages.

## 4. Non-goals (v1)

- No generative AI or language-model features (Writer Tools are a separate module).
- No handwriting recognition. Handwritten documents are routed to manual senior review.
- No guarantee of perfect OCR. Low-confidence values are verified by a human (see US-10).
- No direct filing to IRD portals.
- No client-facing access. Only office staff use the Gate.
- No replacement of senior judgment. The Gate is a filter, not a decision maker.
- No cross-client comparison or benchmarking.

## 5. Users

| Persona | Needs |
|---------|-------|
| Junior accountant | Fast, clear, specific feedback. Know exactly what to fix and why |
| Senior accountant | Only see clean submissions. Edit rules. See repeat-error patterns |
| Manager | Queue visibility, turnaround times, team quality trends |
| Partner | Final approval for high-risk items, assurance of control, audit trail |
| Administrator | Run, back up and secure the system |

## 6. Scope

### 6.1 In scope for MVP
- Intake by email (hashtag routing) and by Google Drive `Inbox/<gate>` folders.
- Any supported file type, with OCR for scans and photos (`OCR_PIPELINE.md`).
- Document classification when no hashtag or folder is given.
- Field extraction with confidence and a human verification screen.
- `#bill` gate fully working, including history-based checks.
- Ticket lifecycle with rounds, findings, approvals, waivers.
- Client master records and service catalogue used by the rules.
- Same-thread email replies and outputs O1 to O6 saved to Drive.
- Drive access control enforced at every step.
- Web dashboard for seniors, managers and partners.
- Audit log, basic reports, 24/7 monitoring.

### 6.2 Next
`#vat`, `#tds`, `#ledger`, `#bank`, `#payroll`, `#itr`, `#mail`, each with its own extraction profiles and outputs.

## 7. User stories and acceptance criteria

### US-1 Submit work by email
As a junior, I email the gate with `#bill`, a client code and the bill template so that I get a review.
- AC1: Subject or first line containing `#bill` routes to the bill gate. Tag matching is case-insensitive.
- AC2: Client code is read from `client:<CODE>` in subject or body. Unknown code gives a reply asking for correction, not a crash.
- AC3: Only allow-listed office senders are processed. Others are ignored and logged.
- AC4: A ticket ID like `QG-2083-0142` is created and appears in every reply subject.
- AC5: Unknown hashtags get a reply listing valid hashtags.
- AC6: Multiple gate tags in one email are rejected with a request to send separately.

### US-2 Receive findings
As a junior, I get a reply in the same thread listing what to fix.
- AC1: Reply arrives within 5 minutes for a submission of up to 10 pages (target, 95th percentile). Longer files get an acknowledgement first.
- AC2: Findings grouped by severity: Blocker, Major, Minor, Info.
- AC3: Each finding has rule ID, plain message, the field or row concerned, how to fix, and a Wiki reference.
- AC4: Reply states Round number and PASSED or NOT PASSED.
- AC5: Reply is threaded correctly in common clients (Gmail, Outlook, mobile).

### US-3 Resubmit
As a junior, I reply to the same thread with a corrected file.
- AC1: Reply is linked to the existing ticket by ticket ID in subject or by message headers.
- AC2: A new Round is created. Previous rounds remain viewable.
- AC3: Findings from the previous round show as Resolved, Still open, or New.
- AC4: A resubmission on a ticket that is already approved is refused with a message.

### US-4 Gate passed, senior review
As a senior, I am notified only when a ticket has no Blocker or Major findings.
- AC1: Senior receives email and sees it in the dashboard queue.
- AC2: Senior can Approve, or Return with comments.
- AC3: Returned comments are emailed to the junior in the same thread and the ticket goes back to the junior with status Returned by Senior.
- AC4: A Return by senior starts a new round on resubmission, and the gate runs again.

### US-5 Final approval
As a manager or partner, I give final approval where the approval matrix requires it.
- AC1: Required approvers are computed from the approval matrix (gate, amount, client risk).
- AC2: Approver cannot be the same person as the submitter.
- AC3: After the last required approval, status becomes Approved and the junior is told it can be released.
- AC4: Approver identity, time and comment are stored.

### US-6 Manage rules
As a senior, I edit rules and see their effect before activating.
- AC1: Rules are YAML in a git repository. The dashboard shows rule sets, versions and status.
- AC2: A new version stays Draft until approved by a user with the Rule Approver role.
- AC3: Dry run lets a senior upload a sample file and see findings without creating a ticket.
- AC4: Each ticket records the rule version used.

### US-7 Manage clients
As a senior, I maintain the client master record used by the Gate.
- AC1: Only seniors and above can create or edit clients.
- AC2: Changes are audit logged with old and new values.
- AC3: Inactive clients cannot receive new tickets.

### US-8 Reports
As a manager, I see quality and turnaround numbers.
- AC1: Reports by junior, client, gate and rule: first-pass rate, average rounds, most failed rules.
- AC2: Time in each state (waiting for junior, in gate, waiting for senior, waiting for approval).
- AC3: Exportable to CSV.

### US-9 Submit any file by email or Drive
As a junior, I send a PDF, a phone photo, a scan or an Excel file, by email or by dropping it in the client's Drive Inbox, and it is read and reviewed.
- AC1: Accepted types and limits are as in `OCR_PIPELINE.md` Section 2. Unsupported types get a reply listing accepted types.
- AC2: Scanned PDFs and images are OCR processed. Native PDFs and Excel files are read without OCR.
- AC3: A Drive submission is identified by the Inbox subfolder (`Inbox/bill/`). A subfolder inside it is one submission with several files.
- AC4: Corrupt, encrypted or infected files are rejected with a clear reason and never stop other work.
- AC5: Reply includes outputs O1 to O4 (reply, findings report, extracted data workbook, annotated source) with Drive links.

### US-10 Verify extracted data
As a junior, I confirm or correct values the Gate was unsure about, so rules judge the right data.
- AC1: Ticket enters `NeedsVerification` when any required field is below the confidence threshold or missing.
- AC2: The screen shows the page image, the box, the value and an edit field.
- AC3: Original OCR value and corrected value are stored. Every edit is audit logged.
- AC4: Seniors see edits made since OCR and which rules they affect.
- AC5: The same file is never OCR processed twice (cache by hash).

### US-11 Unlabelled files
As a junior, I drop a file without a tag and the Gate suggests where it belongs.
- AC1: A rule-based classifier scores the document type.
- AC2: If unsure, the ticket goes to Unrouted and the submitter picks the gate.
- AC3: Unrouted items older than 4 hours remind the submitter and the senior.

### US-12 Review against history
As a senior, I see findings that compare the work with this client's approved past.
- AC1: Gaps and duplicates in invoice numbers, rate drift, outliers, new counterparties and changed PAN are detected (`HISTORY_REFERENCE.md`).
- AC2: Each history finding shows its reference records with Drive links.
- AC3: A senior can Accept exception with a reason and expiry. Arithmetic and identity Blockers cannot be waived.
- AC4: Only approved work enters history. Legacy backfill is labelled unverified until sampled by a senior.
- AC5: With too little history, the Gate says so and does not guess.

### US-13 Drive access control
As a partner, I need assurance that no one sees or reviews files outside their Drive access.
- AC1: Submitter, reviewer and approver must each have Drive access to the client folder.
- AC2: Access is checked at intake, file fetch, dashboard view and output write.
- AC3: Denied attempts are logged and the user gets a clear message.
- AC4: The Gate never creates share links or shares externally.
- AC5: Disabling a Google account removes Gate access too.

### US-14 Always-on service
As a partner, I need the Gate to work at any hour.
- AC1: Submissions made while the server is down are processed after recovery, with none lost.
- AC2: Admins are alerted within 10 minutes of any intake or processing failure.
- AC3: The dashboard shows degraded-service banners (Drive, mail, OCR).
- AC4: Monthly availability of 99.5 percent or better.

### US-15 Outputs
As a junior or senior, I get consistent outputs for each review.
- AC1: Outputs O1 to O6 as in `OCR_PIPELINE.md` Section 11, named by ticket and round, in the client's `GateOutput` folder.
- AC2: A gate certificate is created on final approval listing rounds, rule version, file hashes and approvers.

## 8. Functional requirements

| ID | Requirement | Priority |
|----|-------------|----------|
| FR-01 | Poll mailbox at fixed interval (default 30s), process unseen mail exactly once | Must |
| FR-02 | Parse hashtag, client code, ticket ID, attachments | Must |
| FR-03 | Validate sender against allow-list and mail authentication results | Must |
| FR-04 | Convert any supported file into a structured submission (Excel template, native PDF, OCR) with source evidence and confidence per field | Must |
| FR-05 | Run versioned rule set, produce findings with severity | Must |
| FR-06 | Send threaded reply with findings (plain text and HTML) | Must |
| FR-07 | Maintain ticket state machine and rounds | Must |
| FR-08 | Approval flow driven by approval matrix | Must |
| FR-09 | Audit log of every state change, rule version, user action | Must |
| FR-10 | Dashboard with login, roles, two-factor authentication | Must |
| FR-11 | Rule dry run | Should |
| FR-12 | Diff of findings between rounds | Should |
| FR-13 | Deadline reminders (for example VAT due soon) as Info findings | Should |
| FR-14 | Escalation reminders for tickets idle beyond SLA | Should |
| FR-15 | CSV export of reports and tickets | Should |
| FR-16 | Nepali (BS) and AD dates stored and shown | Must |
| FR-17 | Template download links in every error reply for wrong format | Should |
| FR-18 | Poll Google Drive changes every 30 seconds with a persisted page token | Must |
| FR-19 | Enforce Drive access for submitter, reviewer and approver at every step | Must |
| FR-20 | Pin Drive file revision and checksum per round | Must |
| FR-21 | Antivirus scan and file safety checks before any parsing | Must |
| FR-22 | OCR with preprocessing in a sandboxed worker, English and Nepali | Must |
| FR-23 | Rule-based document classification and Unrouted queue | Must |
| FR-24 | Verification screen with edit audit | Must |
| FR-25 | History store fed only by approved work, plus resumable legacy backfill | Must |
| FR-26 | History-based checks with evidence and learning mode | Must |
| FR-27 | Waivers with reason, expiry and audit | Should |
| FR-28 | Output generation O1 to O6 to Drive | Must |
| FR-29 | Heartbeat, alerts, daily digest and status banners | Must |
| FR-30 | Accuracy corpus run in CI for OCR and extraction | Must |

## 9. Success metrics (measured during pilot)

| Metric | Target |
|--------|--------|
| First-pass rate on `#bill` | Rises each month, 60 percent or higher by month 3 |
| Average rounds per ticket | 2 or lower by month 3 |
| Billing errors found after approval (by client or IRD) | Zero |
| Intake to first reply (up to 10 pages), 95th percentile | 5 minutes or less |
| OCR field accuracy on the corpus | Targets in `OCR_PIPELINE.md` Section 14 |
| History finding false-alarm rate (calibrated rules) | 20 percent or lower |
| Monthly availability | 99.5 percent or higher |
| Senior review time per ticket | Down 30 percent from baseline |
| Duplicate or lost mails | Zero |

## 10. Input contract (key design choice)

Two paths produce the same typed `Submission`, so rules do not care about the source:

1. **Structured path (preferred):** the official Excel template per gate. Fastest, most accurate, no verification needed.
2. **Document path:** any PDF, scan, photo or Word file, read with OCR and extraction, with confidence scores and human verification where needed.

Juniors are encouraged to use the template, and reports show how often each path is used and how often each needs verification.

## 11. Non-functional requirements

- Reliability: no lost or double-processed mail. Replies are idempotent.
- Availability: 24/7 with a 99.5 percent monthly target. Recovery from a server failure within 4 hours using backups (`OPERATIONS.md`).
- Security: allow-listed senders, 2FA for dashboard, encrypted backups, no client data in logs.
- Auditability: every ticket reproducible from stored inputs, rule version and findings.
- Usability: reply readable on a phone in plain text.
- Localization: Nepali Unicode safe. BS and AD dates.

## 12. Assumptions and dependencies

- Firm has an email domain and can create a dedicated mailbox with IMAP and SMTP access.
- Firm uses Google Workspace with a Shared Drive per `DRIVE_INTEGRATION.md`, and admin rights to configure the service account.
- A labelled sample of at least 200 real documents is available for the OCR accuracy programme.
- Partners accept local Tesseract OCR under the firm's definition of no AI.
- Seniors commit time to write and review the first rule set.
- Server, UPS and two internet lines are provided (see office plan document).
- Tax parameters (rates, thresholds, deadlines) are confirmed against current official notices before go-live.

## 13. Risks

| Risk | Mitigation |
|------|------------|
| Poor scans or photos give wrong values | Confidence scoring, verification screen, image-quality tips, accuracy corpus |
| Junior edits OCR values to pass the gate | Edit audit, senior edit panel, highlight edits that flip a rule |
| History produces noisy alerts | Learning mode, false-alarm tracking, waivers |
| Drive access misconfigured | Group-based access, quarterly access review report |
| Rules wrong or outdated | Versioning, senior approval, yearly refresh, golden tests |
| Over-trust in the Gate | Senior review remains mandatory |
| Mailbox provider limits or blocks | Use a dedicated mailbox, rate limits, fallback to dashboard upload |
| Email loops | Ignore auto-generated mail, never reply to own address, per-ticket reply cap |

## 14. Release plan

1. Internal alpha: developers and one senior, fixture data only.
2. Pilot: `#bill` with 2 juniors and 3 clients for one month.
3. Firm-wide `#bill`, then add gates one at a time, each after golden tests pass and a senior signs off.

## 15. Open questions

1. Approval matrix thresholds and who counts as manager versus partner.
2. Do some clients need client-specific invoice formats or series?
3. Should the dashboard allow direct file upload as a fallback to email in MVP?
4. Retention period for tickets and attachments.
