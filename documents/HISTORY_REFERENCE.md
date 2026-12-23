# HISTORY_REFERENCE: Reviewing Against Past Data

Version 0.2 | Used by: `RULES.md` (history checks), `TRD.md` (data model), `DRIVE_INTEGRATION.md` (backfill)

## 1. Purpose

A document can be arithmetically correct and still wrong for this client. History lets the Gate ask: does this match how this client has been billed and booked before? Every check here is deterministic and uses simple statistics. No machine learning.

## 2. What counts as history

| Source | Trust | Feeds |
|--------|-------|-------|
| Tickets that passed the approval matrix and reached Released | High | All history checks |
| Legacy documents backfilled from Drive `Approved/` and `Archive/` | Medium (`legacy-unverified` until a senior samples and confirms) | Continuity, duplicates, rates |
| Client master and service catalogue | High (senior maintained) | Rate and item checks |
| Counterparty master (buyers, vendors) | High after first verified use | New-party flags, name matching |
| Past findings and senior comments | High | Repeat-error detection |
| Accepted exceptions (waivers) | High | Suppress repeated known findings |

Only fully approved work that a senior releases is written into trusted history, in the same database transaction as the release. Migration `0026_approved_bill_history_context.sql` records the released bill's invoice and item rates and idempotently backfills already released tickets. A rejected, returned, or in-progress draft never pollutes history.

## 3. Data model (summary)

`history_facts`: `id, client_id, gate, fact_type, key, period_bs, date_bs, date_ad, amount, quantity, counterparty_id, payload (JSONB), source_ticket_id, source_drive_file_id, source_revision, trust, superseded_by, created_at`.

`counterparties`: `id, client_id, name, normalized_name, pan, first_seen, last_seen, verified`.

`exceptions`: `id, client_id, gate, rule_id, scope_key, reason, created_by, approved_by, created_at, expires_at, status`.

Derived views (materialised and refreshed on approval): invoice register per client and series, rate history per service item, monthly totals per client and gate, counterparty statistics.

Facts are immutable. A correction creates a new fact and marks the old one `superseded_by`.

## 4. History checks

| Code | Check | Method | Default severity |
|------|-------|--------|------------------|
| HIST-01 | Number continuity | Next number equals last approved plus one in the series, else list gaps | Major |
| HIST-02 | Exact duplicate | Same client, counterparty, invoice number (or same date, amount and description hash) already approved | Blocker |
| HIST-03 | Fuzzy duplicate | Counterparty name similarity (`rapidfuzz` token-set ratio at or above 92) and amount within tolerance and date within 7 days of an existing record | Major |
| HIST-04 | Rate drift | Item rate differs from the last 6 approved rates for the same item by more than the parameter percentage | Minor (Major once calibrated) |
| HIST-05 | Amount outlier | Robust z-score of the amount against that client and item history exceeds 3.5. Score = 0.6745 x (x - median) / MAD | Info, then Minor |
| HIST-06 | Month-on-month variance | Total or VAT for the period differs from the prior period by more than threshold percent | Minor |
| HIST-07 | Missing recurring item | A monthly recurring invoice (seen in at least 3 of the last 4 months) is absent this month | Info |
| HIST-08 | New counterparty | Buyer or vendor never seen for this client, so verify PAN and name | Info |
| HIST-09 | Counterparty PAN changed | Same counterparty name, different PAN than before | Major |
| HIST-10 | Carry-forward | Opening balance equals prior approved closing balance | Blocker |
| HIST-11 | Repeat error | Same rule failed for the same submitter 3 or more times in 30 days | Info (to the junior and senior) |
| HIST-12 | Round regression | A finding that was resolved in the previous round has returned | Major |
| HIST-13 | Prior exception | An identical finding was waived earlier and is still valid | Suppressed with a note |

Each check needs a minimum sample (default 5 prior data points for statistical checks). With less, the Gate reports `insufficient history` as an Info note and does not guess.

## 5. Evidence in findings

History findings must show their evidence, so seniors can judge fast:

```
HIST-04 | Line 2 | Rate 4,500 is 38% above the median of the last 6 invoices for "Monthly bookkeeping" (3,250).
Reference: QG-2083-0090 (3,200), QG-2083-0112 (3,250), QG-2083-0131 (3,250) ... [Drive links]
```

Reference links open Drive files, and are shown only if the viewer has Drive access (`DRIVE_INTEGRATION.md` AC-2).

## 6. Waivers (accepted exceptions)

Statistical findings are sometimes legitimate (a one-off project, a price change). A senior can **Accept exception** on a finding with a mandatory reason and an optional expiry. The exception is scoped to client, rule and key (for example item "Annual audit"). Rules:

- A waiver never removes a Blocker for arithmetic or identity (PAN, totals). Only history-based Major, Minor and Info findings can be waived.
- Waivers are audit logged and listed on the Waivers screen in the desktop app for periodic review.
- A new price agreement should update the client service catalogue, not rely on repeated waivers.

## 7. Cold start and calibration

- First 3 months or while a client has fewer than 5 data points: statistical checks run in **learning mode**, reported as Info only.
- Seniors review a weekly list of history findings and mark each Useful or False alarm. The Gate computes a false-alarm rate per rule.
- A rule is promoted from Info to Minor or Major only when its false-alarm rate is 20 percent or lower over at least 30 findings.
- Parameter thresholds (percentages, windows, z-score limit) are in the dated parameter file and tuned from this data.

## 8. Backfill of legacy data

1. Admin selects client folders (`Approved/`, `Archive/`) and a date range.
2. The backfill job runs files through the OCR pipeline at low priority (night hours preferred) so live submissions are never delayed.
3. Results stored as `history_facts` with trust `legacy-unverified` and the Drive file reference.
4. A senior samples at least 20 records per client and confirms. Confirmed batches are promoted to trust Medium or High.
5. Backfill is resumable and idempotent (keyed by Drive file ID and revision).

## 9. Privacy and access

- History queries are scoped to one client. Cross-client comparison is off.
- Any desktop app view of history evidence checks the viewer's Drive/client access.
- Aggregate benchmarks across clients (for example typical rates) are not part of v0.2. Revisit only with partner approval.

## 10. Performance

Indexes on `(client_id, gate, fact_type, key)` and `(client_id, period_bs)`. History context for one submission is loaded in one query batch before the engine runs, so the engine stays pure (`ARCHITECTURE.md` Section 8). Target: history load under 300 ms.

## 11. Testing

- Synthetic history fixtures per check (clean series, gap, duplicate, drift, outlier, new party, changed PAN).
- Property tests for robust statistics (outputs stable under shuffled input, identical under repeated runs).
- Regression pack with a realistic year of invoices for 3 sample clients, expected finding counts recorded.

## 12. M14 Intake and Workspace Integration

- Drive Link Gate app/email requests use the same client-scoped `HistoryContext` and deterministic history checks as Check File. A Drive folder/code mismatch is rejected or held for verification before it can create a misleading history result.
- Batch checking compares bills with earlier items in the same batch for duplicate file hashes and client/invoice identity, and loads the same client's released-history context for each check. Temporary batch comparisons do not become `history_facts` and do not suppress approved-history checks.
- A corrected Drive file creates a new round on the same non-final ticket. Only the release transition after final approval writes trusted facts, preserving the immutable-history rule. Desktop and worker checks load same-client approved history before the deterministic engine runs.
- Compliance deadline completion, pending-document tracking, task comments, timers, and leave handover are operational data; none of them is a source of trusted accounting history.
- Ticket, document, batch, and search results remain scoped to the authorized client. Cross-client history or batch comparison is prohibited.
