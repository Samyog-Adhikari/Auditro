# CONVENTIONS: Engineering Rules

For developers and coding agents working on the Gate. Read `PRD.md`, `ARCHITECTURE.md`, `TRD.md` and `RULES.md` first. If code and documents disagree, stop and raise it. Do not silently choose.

## 1. Non-negotiables

1. **No generative AI and no external AI or OCR services.** OCR is local Tesseract only. No model downloads beyond the approved language data, no telemetry to third parties.
2. **Money is `Decimal`.** Never `float`. Parse strings to `Decimal`, store `NUMERIC(18,2)`, round only where `RULES.md` says.
3. **No `eval`, `exec`, `pickle` on untrusted data, or `yaml.load`.** Use `yaml.safe_load` and Pydantic.
4. **The rule engine is pure.** No database, network, file or clock access inside `rules/`. Pass everything in.
5. **State changes go through the state machine** and write an audit entry in the same transaction.
6. **Mail processing is idempotent.** Re-running a task never double-replies or double-creates.
7. **No client data in logs.** No PAN, names, amounts or file content. IDs and codes only.
8. **Secrets never committed.** Use environment variables.
9. **Every rule has a passing and a failing fixture.**
10. **Tax values are parameters**, never hard-coded in Python or rule logic.
11. **Drive access is checked at every step** (intake, fetch, view, write). Deny by default. Never create share links.
12. **All file parsing and OCR run in the sandbox container** with no network and resource limits. Every file is virus scanned first.
13. **Never trust extracted data silently.** Carry confidence and source with every OCR value. Low-confidence values go to verification.
14. **Only approved work enters history**, in the approval transaction. History is immutable (supersede, never edit).
15. **Pollers resume from stored tokens.** Mail UIDs and Drive page tokens are persisted so downtime loses nothing.
16. **Pin what you review.** Store Drive file ID, revision and hashes for every round.

## 2. Python style

- Python 3.12. Type hints everywhere. `mypy --strict` must pass on `rules/`, `tickets/`, `utils/`, `ingest/`.
- Format and lint with `ruff`. Line length 100.
- Small functions, one job each. Prefer pure functions and dataclass or Pydantic models over dicts.
- Names: modules and functions `snake_case`, classes `PascalCase`, constants `UPPER_CASE`.
- Public functions have docstrings that state inputs, outputs and failure cases.
- No wildcard imports. No circular imports. Follow the dependency direction in `ARCHITECTURE.md` Section 4.
- Raise domain exceptions (for example `InvalidTransition`, `SubmissionParseError`), not bare `Exception`. Catch narrowly.
- Datetimes are timezone-aware UTC internally. Convert at the edge. Use `utils/dates_bs.py` for BS.

## 3. Flask conventions

- Application factory `create_app(config)`. No global app object.
- One blueprint per module. Views are thin: validate input, call a service, return a response.
- Business logic lives in `services`, not in views or models.
- Request and response bodies are Pydantic models declared with Spectree.
- Consistent JSON error shape from `TRD.md` Section 9. A single error handler registers all mappings.
- Auth and role checks through decorators (`@login_required`, `@requires_role("senior")`). Never inline role strings in views.
- Use CSRF protection for all browser form posts. HTMX requests carry the token.

## 4. Database rules

- SQLAlchemy 2.0 style (`select()`, typed `Mapped[]`).
- Every schema change is an Alembic migration, reviewed, reversible where possible. No manual DDL.
- Constraints in the database: foreign keys, unique, not null, check. Do not rely on app code alone.
- One transaction per unit of work. Ticket status change, round, findings and audit entry commit together.
- Use `SELECT ... FOR UPDATE` on the ticket row when processing a round to avoid concurrent updates.
- `audit_log` is insert-only. Do not write code that updates or deletes it.

## 5. Celery task rules

- Tasks take IDs, not objects. Load fresh from the database inside the task.
- Tasks are idempotent and safe to retry. Use unique keys and status checks.
- Set `acks_late`, retry with exponential backoff, maximum 3 retries, then mark `Error` and alert the admin.
- Time limits on every task (soft and hard).
- A Redis lock protects `poll_mailbox` from overlapping runs.

## 6. Mail rules

- Never reply to automated mail, to the gate's own address, or to non-allow-listed senders.
- Always set `In-Reply-To`, `References`, `Auto-Submitted: auto-replied` and the ticket header.
- Plain text first, HTML as a second part. Replies must read well on a phone.
- Truncate findings in email at 25 and link to the dashboard for the rest.
- Never attach the junior's file back. Link to the dashboard instead.

## 7. Testing rules

- Test pyramid: many unit tests, rule golden tests, a smaller set of integration tests, a few end-to-end scripts.
- Use `hypothesis` for money, rounding, BS dates and amount-in-words.
- No test depends on the current date. Inject the date.
- Fixtures are small and named for what they prove (`bill_vat_wrong_13pct.xlsx`).
- CI fails on: lint, type errors, test failures, coverage below thresholds, `bandit` high findings, `pip-audit` vulnerabilities, rule load validation errors.

## 8. Git and review

- Trunk-based with short branches. Branch names `feat/`, `fix/`, `rule/`, `chore/`.
- Commit messages: `type(scope): summary` (for example `rule(bill): add BILL-014 VAT check`).
- Every change is reviewed. Rule changes need review by a senior (not the author) in addition to code review.
- Pull request template: what, why, tests added, docs updated, migration included yes or no, risk.
- No force push to main. Tag releases `vMAJOR.MINOR.PATCH`.

## 9. Documentation rules

- Keep these five documents in sync with the code. A change to behaviour updates the document in the same pull request.
- Every new check type is added to `RULES.md` Section 4.
- Every new environment variable is added to `.env.example` and `TRD.md` Section 3.
- Decisions that change architecture get an ADR line in `ARCHITECTURE.md` Section 13.

## 10. Definition of done

A task is done when: code merged, tests added and passing, types and lint clean, migration (if any) included and tested up and down, docs updated, audit logging present for state changes, no sensitive data in logs, and a reviewer approved.

## 11. Instructions for a coding agent

1. Work milestone by milestone as in `README.md`. Do not start the next milestone until the current one meets its "Done when" statement.
2. At the start of each task, state which document sections you are implementing.
3. Write tests first or alongside. Show test results.
4. Ask before adding a dependency not listed in `TRD.md` Section 1.
5. Never invent tax rates, thresholds or deadlines. Use parameters marked `CONFIRM` and report them.
6. Keep changes small. One concern per pull request.
7. If a requirement is ambiguous, list the options and ask, instead of guessing.
8. Do not weaken a rule, test or security control to make something pass.

## 12. Suggested first tasks (M0 and M1)

1. Scaffold repo with `uv`, `pyproject.toml`, `ruff`, `mypy`, `pytest`, pre-commit.
2. `create_app()`, settings, `/health` and `/ready`.
3. Docker Compose with web, worker, beat, postgres, redis, caddy.
4. Alembic baseline and models for users, clients, tickets, rounds, findings, approvals, mail_messages, audit_log.
5. State machine module with full transition table and unit tests for every allowed and forbidden transition.
6. Audit logger and DB role permissions.
7. CI pipeline.

## 13. Spike tasks before building extraction (M3)

1. Build the sandboxed OCR container and a CLI that takes a file and outputs text, word boxes and confidence.
2. Collect and label the 200-document accuracy corpus.
3. Implement preprocessing and multi-pass OCR, measure accuracy and seconds per page on target hardware.
4. Prototype anchor-based extraction for `#bill` and report field-level accuracy per capture type.
5. Report: what share of documents pass without verification, what share need it, what cannot be read.
6. Decide server sizing and verification workload from the results.

## 14. Spike tasks for Drive (M4)

1. Create a test Shared Drive and service account, test both auth patterns (DWD impersonation and plain membership).
2. Prove access denial: a user without folder access must fail at intake, fetch, view and output write.
3. Prove `changes.list` resume after stopping the poller for an hour.
4. Prove settling logic with large file uploads.
