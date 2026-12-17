# Quality Review Gate: Project Documents

Working documents for building the **Quality Review Gate**, the main feature of the office management system for a Nepal accounting and bookkeeping practice. Scope of this document set: the Gate only.

Mode: **no generative AI**. The Gate is a deterministic, rule-based engine. OCR runs locally with Tesseract (a classic character recogniser, offline, not generative). Source documents live in Google Drive with Drive's own access control. No file or text is sent to any AI or OCR vendor.

## Reading order

| # | File | What it answers |
|---|------|-----------------|
| 1 | `PRD.md` | What are we building and why? Users, scope, user stories, acceptance criteria |
| 2 | `ARCHITECTURE.md` | How is it shaped? Components, flows, state machine, deployment |
| 3 | `TRD.md` | How exactly is it built? Stack, data model, API, pipelines, security, testing |
| 4 | `RULES.md` | What does the Gate check? Rule format, check types, `#bill` rule set, history rules |
| 5 | `OCR_PIPELINE.md` | How any file (PDF, image, Excel, Word) becomes checkable data, and what outputs are made |
| 6 | `DRIVE_INTEGRATION.md` | How Google Drive is read and written, with access control |
| 7 | `HISTORY_REFERENCE.md` | How reviews use past approved data |
| 8 | `OPERATIONS.md` | How it runs 24/7 and recovers |
| 9 | `CONVENTIONS.md` | Engineering rules for humans and coding agents |

## One-paragraph summary

A junior submits work by email (hashtag such as `#bill`) or by dropping files in the client's Drive `Inbox/<gate>` folder. The files can be PDFs, scans, phone photos, Excel, Word or Google Docs. The Gate checks the submitter may access the client's folder, runs security checks, reads the file (OCR when needed), identifies the document type, extracts fields with their confidence, and asks the submitter to verify any doubtful values. It then runs the versioned rule set against the data, the client master record and the client's approved history, and replies in the same thread with severity-ranked findings plus a findings report, extracted-data workbook and annotated source saved to Drive. The junior fixes and resubmits. When no Blocker or Major remains, the ticket goes to a senior, then to a manager or partner per the approval matrix. A gate certificate is produced on approval. Everything is audit logged. The service runs 24/7 and loses no submission during outages.

## Build order (milestones)

| Milestone | Outcome | Done when |
|-----------|---------|-----------|
| M0 Skeleton | Repo, Docker Compose, Postgres, Redis, CI, health endpoint | `docker compose up` is healthy; CI green |
| M1 Domain core | Users, clients, tickets, rounds, findings, audit, migrations, state machine | A ticket moves through states via API |
| M2 Rule engine | Loader, validator, check types, runner, golden tests (structured input) | `#bill` rules run on fixtures with expected findings |
| M3 OCR spike (start early, runs in parallel with M1 and M2) | Sandboxed OCR container, preprocessing, accuracy corpus, measured seconds per page | Accuracy report on 200+ real documents; real workload estimate |
| M4 Intake and access | Mail poller, Drive poller, access checks, file pinning, ClamAV, working-copy store | Files from mail and Drive reach the pipeline only when the submitter has access |
| M5 Extraction and verification | Classifier, profiles, field extraction, confidence, verification screen | Bill documents become a `Submission` with evidence, in accuracy targets or with verification |
| M6 History | History store, backfill, history checks, waivers | Past approved data changes findings as specified |
| M7 Review flow and outputs | Approvals, threaded replies, O1 to O6 outputs to Drive | Full lifecycle works by email, Drive and dashboard |
| M8 Dashboard and 24/7 hardening | Queue, reports, monitoring, alerts, runbooks, backup drill | Failure drills pass (power loss, Google outage, mail outage) |
| M9 Pilot | 2 juniors, 3 clients, 1 month on `#bill` | PRD metrics collected and reviewed |
| M10 Expansion | `#vat`, `#tds`, `#ledger`, `#bank`, `#payroll`, `#itr`, `#mail` | Each gate has rules, fixtures, profiles, senior sign-off |

## Decisions already made

- Python 3.12 and Flask 3 (application factory and blueprints); PostgreSQL 16; Celery with Redis.
- OCR: Tesseract 5 (English and Nepali) with OpenCV preprocessing, local and sandboxed.
- Any supported file type is accepted. The official Excel template remains the fastest, most accurate path.
- Google Drive (Shared Drive) is the document store. Drive permissions are the source of truth for who can see client files.
- Rules are YAML in git, validated, approved by a senior. Tax values live in dated parameter files.
- Reviews use approved history for the same client only.
- Replies go in the same email thread. Outputs are saved to Drive.

## Open items (owner decisions needed)

1. Partners confirm that local Tesseract OCR is acceptable under "no AI" (`OCR_PIPELINE.md` Section 1).
2. Confirm Google Workspace and Shared Drive, and whether domain-wide delegation is allowed (`DRIVE_INTEGRATION.md` Section 5).
3. Accept that source documents stay in Google Drive and decide retention of OCR text on the server (`DRIVE_INTEGRATION.md` Section 13).
4. Approval matrix thresholds (`RULES.md` Section 9).
5. Tax parameters marked `CONFIRM` verified against official IRD sources (`RULES.md` Section 7).
6. Server size after the OCR spike; whether to fund a warm standby (`OPERATIONS.md` Sections 9 and 13).
7. Mail provider and mailbox access method.
