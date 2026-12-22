# RULES: Gate Rule Specification

Version 0.2 | Defines how rules are written, versioned, tested and enforced, and contains the first rule set (`#bill`).

## 1. Principles

1. **Rules are data, not code.** Seniors write YAML. Developers write the check functions the YAML refers to.
2. **Deterministic.** The same input and the same rule version always give the same findings.
3. **Explainable.** Every finding says what is wrong, where, how to fix it, and which Wiki page explains the rule.
4. **Versioned and approved.** No rule goes live without a senior with Rule Approver permission approving that version.
5. **Parameters are separate from rules.** Rates, thresholds and dates live in a dated parameter file so the yearly refresh is one file change.
6. **Tested.** Every rule has at least one fixture that must trigger it and one that must not.
7. **Honest about limits.** The Gate checks mechanical and compliance consistency. It does not judge business substance. Senior review is still required.
8. **Evidence-aware.** A rule that depends on an OCR value knows how confident that value is. Unverified evidence cannot produce a silent pass or an unfair fail.
9. **History-aware.** Rules may compare with the client's approved past, always with the evidence shown.

## 2. Folder layout

```
rules/
  approval_matrix.yaml
  params/
    fy_2083_84.yaml          # tax and threshold parameters for the fiscal year
  bill/
    ruleset.yaml             # metadata + rule list
    messages_np.yaml         # optional Nepali message variants (later)
  vat/ ...
  tds/ ...
tests/golden/bill/
  BILL-012/
    pass_01.xlsx
    fail_01.xlsx
    expected.yaml            # exact findings expected for fail files
```

## 3. Rule set file format

```yaml
gate: bill
version: 1.0.0
status: draft                  # draft | approved | retired (status is also tracked in the database)
effective_from_bs: "2083-04-01"
params: fy_2083_84             # parameter file to use
pass_policy:
  fail_on: [blocker, major]    # gate passes only if none of these severities exist
rules:
  - id: BILL-004
    title: Buyer PAN present
    severity: blocker
    when:
      all:
        - { ref: client.pan_required_on_invoice, equals: true }
    check:
      type: required_field
      field: header.buyer_pan
    message: "Buyer PAN is missing."
    fix_hint: "Enter the buyer PAN in cell {cell}. The client record says PAN is required on invoices."
    wiki_ref: "billing-standard#buyer-pan"
    tags: [legal, header]
```

### Field reference

| Key | Required | Meaning |
|-----|----------|---------|
| `id` | yes | `<GATE>-<NNN>`, never reused, never renamed |
| `title` | yes | Short name shown to seniors |
| `severity` | yes | `blocker`, `major`, `minor`, `info` |
| `when` | no | Applicability condition. If it is false the rule is skipped |
| `check` | yes | One check object (type and parameters) |
| `message` | yes | Text shown to the junior. May use placeholders |
| `fix_hint` | no | How to fix. May use placeholders |
| `wiki_ref` | recommended | Wiki page and anchor |
| `tags` | no | For filtering and reports |
| `since` | no | Version in which the rule was added |
| `deprecated` | no | If true, rule is skipped and kept only for history |

### `when` conditions

Declarative only, no expressions:

```yaml
when:
  all:                         # or any:, not:
    - { ref: client.vat_registered, equals: true }
    - { ref: header.grand_total, gt: 10000 }
```
Operators: `equals`, `not_equals`, `gt`, `gte`, `lt`, `lte`, `in`, `not_in`, `is_null`, `not_null`. Values may be literals or `param: <name>` references to the parameter file.

### Placeholders in messages

`{field}`, `{cell}`, `{row}`, `{expected}`, `{actual}`, `{rule_id}`, `{param.vat_rate}`. Unknown placeholders fail validation at load time.

## 4. Check type catalogue

All numeric work uses `Decimal`. Rounding mode default is half-up to 2 places, set in parameters.

| Type | Purpose | Key parameters |
|------|---------|----------------|
| `required_field` | Value present and not blank | `field` |
| `regex` | Value matches pattern | `field`, `pattern`, optional `flags` |
| `one_of` | Value in allowed list | `field`, `values` or `param` |
| `equals_ref` | Value equals a client field | `field`, `ref`, `normalize` (trim, casefold, collapse spaces) |
| `compare` | Numeric or date comparison between two fields or constants | `left`, `op`, `right` |
| `arithmetic` | Compute from named fields and compare to another field within tolerance | `expr` (whitelisted: numbers, fields, + - * / parentheses, `round()`), `equals_field`, `tolerance` |
| `sum_equals` | Sum of a column equals a field | `column`, `equals_field`, `tolerance` |
| `each_row` | Apply a nested check to every row in a table | `table`, `check` |
| `date_bs_valid` | Value is a real BS date | `field` |
| `date_in_window` | Date within fiscal year, not in the future, within N days | `field`, `window` |
| `sequence_next` | Number equals last used number plus one in the client series; flags gaps and duplicates | `field`, `series_ref` |
| `no_duplicates` | No repeated value in a column or against history | `field` or `column`, `scope` |
| `lookup_in_catalog` | Row value matches an entry in the client service catalogue | `column`, `catalog` |
| `rate_within_agreed` | Rate within agreed rate and tolerance | `column`, `tolerance_pct` |
| `words_match_amount` | Amount in words equals the number (English and lakh/crore aware) | `words_field`, `amount_field` |
| `blocklist_terms` | Text does not contain vague or banned terms | `field`, `terms` or `param` |
| `min_length` | Text at least N characters | `field`, `min` |
| `attachment_present` | Required attachment exists | `kind` |
| `pdf_contains` | PDF text layer contains expected values | `values` (list of field refs) |
| `custom` | Named Python function registered in the check registry | `fn`, `args` |
| `confidence_at_least` | Require verified or high-confidence evidence for listed fields | `fields`, `min` |
| `history_next_number` | Next number in the client series, lists gaps | `field`, `series_ref` |
| `history_duplicate` | Exact or fuzzy duplicate against approved records | `keys`, `fuzzy_threshold`, `date_window_days` |
| `history_rate_drift` | Rate versus median of last N approved rates for the item | `column`, `window`, `max_pct` |
| `history_outlier` | Robust z-score against client history | `field`, `scope`, `z_max`, `min_samples` |
| `history_period_variance` | Change versus prior period | `field`, `max_pct` |
| `history_missing_recurring` | Expected recurring item absent | `lookback_months`, `min_hits` |
| `history_counterparty` | New counterparty, changed PAN | `fields` |
| `history_carry_forward` | Opening equals prior closing | `opening_field`, `closing_ref` |
| `history_repeat_error` | Same rule failed repeatedly by submitter | `window_days`, `count` |

Adding a check type requires: function, typed parameter model, unit tests, entry in this table.

### 4.1 Confidence-aware evaluation

Every value has `status`: `template` (certain), `accepted`, `unverified`, `verified`, `corrected`. For each finding the engine records the lowest confidence among the values it used (`evidence_confidence`).

- If any value used by a **Blocker or Major** rule is `unverified` and below the verify threshold, the rule does not decide. It emits `EXT-LOW` (Major): "Check the highlighted value before this can be judged", and the ticket goes to `NeedsVerification` before the gate can pass or fail on it.
- Values that are `verified` or `corrected` are treated as certain, but the correction is recorded and shown to the senior.
- Arithmetic rules that fail on OCR data first retry with the next best OCR candidate for the involved cells. If a candidate satisfies the arithmetic, the engine reports a low-confidence extraction issue instead of an accounting error.

### 4.2 Extraction rules

| ID | Severity | Check |
|----|----------|-------|
| EXT-001 | Major | Required field not found in the document |
| EXT-002 | Major | Required field below the verify threshold (needs verification) |
| EXT-003 | Minor | Two conflicting values found for the same field |
| EXT-004 | Info | Document was a low quality photo or scan. Suggest a better scan |
| EXT-005 | Major | Handwritten or unsupported content detected, manual review needed |

## 5. Finding output contract

```yaml
rule_id: BILL-014
severity: blocker
message: "VAT amount does not match 13 percent of taxable total."
fix_hint: "Expected 1,560.00 but found 1,300.00 in cell F24."
location: { sheet: Invoice, cell: F24 }
wiki_ref: "billing-standard#vat"
status_vs_previous: new        # new | still_open | resolved
evidence_confidence: 0.93      # lowest confidence among values used (1.0 for template data)
evidence: { page: 1, bbox: [0.70, 0.82, 0.95, 0.87], raw: "1,300.00" }
references: []                 # history findings list approved records with Drive links
```
Findings are sorted by severity, then by rule ID. In email, at most 25 findings are listed per round and the remainder is summarised as a count, with all findings visible in the desktop app.

## 6. Severity definitions

| Severity | Meaning | Blocks gate |
|----------|---------|-------------|
| blocker | Legal, arithmetic or identity error. Document would be wrong | Yes |
| major | Likely to cause client, audit or IRD problems | Yes |
| minor | Quality or consistency problem | No |
| info | Reminder or suggestion (deadlines, tips) | No |

A senior may downgrade a severity only by publishing a new rule version.

## 7. Parameters file (dated)

```yaml
# rules/params/fy_2083_84.yaml
fiscal_year_bs: "2083/84"
fiscal_year_start_bs: "2083-04-01"
fiscal_year_end_bs: "2084-03-32"
rounding: { mode: half_up, places: 2 }
tolerance_amount: "0.01"
vat:
  standard_rate: "0.13"          # CONFIRM against current Finance Act before go-live
tds: {}                          # categories and rates added by TDS gate. CONFIRM before use
buyer_pan_required_above: null   # CONFIRM threshold with current IRD guidance; null means follow client flag only
invoice_title_vat: "Tax Invoice"
vague_terms: ["misc", "miscellaneous", "others", "various", "service", "work", "charges"]
min_description_length: 8
ocr:
  confidence_accept: 0.90
  confidence_verify: 0.70
history:
  min_samples: 5
  rate_drift_pct: 25            # tune from pilot data
  outlier_z_max: 3.5
  fuzzy_name_threshold: 92
  duplicate_date_window_days: 7
  period_variance_pct: 40       # tune from pilot data
  recurring_lookback_months: 4
  recurring_min_hits: 3
  repeat_error_window_days: 30
  repeat_error_count: 3
  learning_mode_months: 3
```

**Rule for parameters:** every value that can change by budget or notice lives here. Each value has a comment `CONFIRM` until a senior verifies it against the official source and records the source reference in the Wiki. Go-live is blocked while any `CONFIRM` remains in a parameter used by an approved rule.

## 8. First rule set: `#bill` (MVP)

### 8.1 Submission fields (Excel named ranges, or extracted by OCR with the same names)

Header: `invoice_no`, `invoice_date_bs`, `seller_pan`, `buyer_name`, `buyer_pan`, `title`, `discount`, `taxable_total`, `vat_amount`, `grand_total`, `amount_in_words`, `payment_terms_days`.
Lines table: `description`, `quantity`, `rate`, `amount`, `vat_applicable`.

### 8.2 Rule list

| ID | Severity | Check | Notes |
|----|----------|-------|-------|
| PARSE-001 | blocker | Template version supported | Reply includes template link |
| PARSE-002 | blocker | All required named ranges present and readable | Cell reference in message |
| PARSE-003 | blocker | No Excel error values (`#REF!`, `#DIV/0!`, `#N/A`) | Location given |
| BILL-001 | blocker | Client code resolves to an active client | Done at intake |
| BILL-002 | blocker | `buyer_name` equals client legal name (normalised) | Ignore case and extra spaces |
| BILL-003 | blocker | `seller_pan` equals the firm or client issuing the bill per client record | Seller is the entity named in client record |
| BILL-004 | blocker | `buyer_pan` present when client flag requires | `when` on client flag |
| BILL-005 | blocker | PAN fields are exactly 9 digits | Regex `^\d{9}$` |
| BILL-006 | major | `invoice_no` matches series pattern in client record | Regex per client |
| BILL-007 | blocker | `invoice_no` not already used for this client series | History lookup |
| BILL-008 | major | `invoice_no` is next in sequence (no gap) | Gap message lists missing numbers |
| BILL-009 | blocker | `invoice_date_bs` is a valid BS date | |
| BILL-010 | major | Invoice date inside the open fiscal year and not in the future | Window from params |
| BILL-011 | major | Title equals "Tax Invoice" when client is VAT registered | Param `invoice_title_vat` |
| BILL-012 | blocker | Each line: `quantity * rate` equals `amount` within tolerance | `each_row` + `arithmetic` |
| BILL-013 | blocker | Sum of line amounts minus discount equals `taxable_total` | `sum_equals` |
| BILL-014 | blocker | `vat_amount` equals taxable VAT-applicable total times VAT rate | Uses `vat_applicable` per line |
| BILL-015 | blocker | VAT is zero when no line is VAT applicable | |
| BILL-016 | blocker | `grand_total` equals `taxable_total + vat_amount` | |
| BILL-017 | blocker | No negative quantity, rate or amount | |
| BILL-018 | major | Amount in words matches `grand_total` | Lakh and crore aware |
| BILL-019 | minor | Line descriptions not vague and at least minimum length | Param lists |
| BILL-020 | major | Each description matches an item in the client service catalogue | `lookup_in_catalog` |
| BILL-021 | major | Each rate within agreed rate tolerance | Tolerance in param |
| BILL-022 | major | VAT flag per line agrees with the catalogue item | Exempt items must not carry VAT |
| BILL-023 | minor | Payment terms present and equal to client terms | |
| BILL-024 | major | PDF attached and its text contains invoice number and grand total | Skipped if no PDF required for client |
| BILL-025 | info | TDS may apply to this service category | Shown when catalogue flag is set |
| BILL-026 | info | Upcoming VAT filing deadline reminder | Date from params, to be confirmed |
| BILL-027 | major | Invoice not an exact duplicate of an approved invoice | History (HIST-02). Duplicate by number or by same date, amount and description |
| BILL-028 | major | Fuzzy duplicate: same buyer, similar amount, within window | HIST-03 |
| BILL-029 | minor | Rate within drift limit of recent approved rates for the item | HIST-04, learning mode first |
| BILL-030 | info | Amount within normal range for this client and item | HIST-05, minimum samples |
| BILL-031 | info | Buyer is new for this client | HIST-08 |
| BILL-032 | major | Buyer PAN equals the PAN previously recorded for this buyer | HIST-09 |
| BILL-033 | info | Recurring monthly invoice missing this month | HIST-07 |
| BILL-034 | major | A finding resolved last round has returned | HIST-12 |
| BILL-035 | info | Repeated error pattern for this submitter | HIST-11 |

### 8.3 Sample rule definitions (YAML)

```yaml
- id: BILL-012
  title: Line amount equals quantity times rate
  severity: blocker
  check:
    type: each_row
    table: lines
    check:
      type: arithmetic
      expr: "quantity * rate"
      equals_field: amount
      tolerance: { param: tolerance_amount }
  message: "Line {row}: amount does not equal quantity times rate."
  fix_hint: "Expected {expected} but found {actual}."
  wiki_ref: "billing-standard#line-math"

- id: BILL-014
  title: VAT equals rate times VAT-applicable taxable value
  severity: blocker
  check:
    type: arithmetic
    expr: "round(vat_base * {param.vat.standard_rate}, 2)"
    where:
      vat_base: "sum(lines.amount where lines.vat_applicable) - header.discount_on_vat_lines"
    equals_field: header.vat_amount
    tolerance: { param: tolerance_amount }
  message: "VAT amount does not match the VAT rate applied to VAT-applicable lines."
  fix_hint: "Expected {expected} but found {actual}."
  wiki_ref: "billing-standard#vat"

- id: BILL-008
  title: Invoice number is next in sequence
  severity: major
  check: { type: sequence_next, field: header.invoice_no, series_ref: client.invoice_series }
  message: "Invoice number is not the next number in this client series."
  fix_hint: "Last used was {expected_prev}. Use {expected}, or record why a number was skipped."
  wiki_ref: "billing-standard#numbering"
```

Note: discount handling on mixed VAT and non-VAT lines must be agreed with seniors and stated in the Wiki before BILL-014 is finalised. Until then the template should apply discount per line.

### 8.4 Email reply template

```
Subject: Re: #bill <original subject> [QG-2083-0142] Round 2

Result: NOT PASSED. 1 Blocker, 1 Major, 2 Minor. (Round 1: 3 Blockers, 2 Major)

Resolved since last round: BILL-004, BILL-005, BILL-012

BLOCKERS
1. BILL-014 | Cell F24 | VAT amount does not match the VAT rate applied.
   Fix: Expected 1,560.00 but found 1,300.00.
   Read: billing-standard#vat

MAJOR
2. BILL-008 | Cell C3 | Invoice number is not next in sequence.
   Fix: Last used was 0451. Use 0452 or record why it was skipped.

MINOR
3. BILL-019 | Row 3 | Description "misc" is vague.

Fix and reply to this email to resubmit. Template: <link>
This is an automated review. Senior review follows after the gate is passed.
```

## 8.5 History-based rules and waivers

History rules follow `HISTORY_REFERENCE.md`. Points to note when writing them:

- Statistical rules start in **learning mode** (Info only) and are promoted to Minor or Major by a senior when the false-alarm rate is 20 percent or lower over 30 findings.
- They need a minimum sample size and say `insufficient history` otherwise.
- A history Major, Minor or Info finding can be waived by a senior with a reason and expiry. Blockers for arithmetic, identity or duplicates by exact number cannot be waived.
- A valid waiver suppresses the identical finding and adds the note "Previously accepted: <reason>".
- Findings show their reference records with Drive links, visible only to users with Drive access.

## 9. Approval matrix

```yaml
# rules/approval_matrix.yaml
default:
  steps:
    - { role: senior }
gates:
  bill:
    steps:
      - { role: senior }
    escalate:
      - when: { any: [ { ref: header.grand_total, gt: 500000 }, { ref: client.risk_level, equals: high } ] }
        add_steps: [ { role: partner } ]
  vat:
    steps: [ { role: senior }, { role: manager } ]
  itr:
    steps: [ { role: senior }, { role: partner } ]
rules:
  submitter_cannot_approve: true
  same_person_cannot_approve_twice: true
  sla_hours: { senior: 24, manager: 24, partner: 48 }   # reminder then escalation
```
Threshold values are placeholders to be decided by the partners.

## 10. Rule lifecycle

```
Draft (edit in git branch) -> Peer review (another senior) -> Golden tests pass in CI
-> Approved by Rule Approver -> Activated (effective date) -> Retired when replaced
```
- Version numbers: `MAJOR.MINOR.PATCH`. New or removed blocking rules or severity changes bump MINOR or MAJOR. Wording-only changes bump PATCH.
- Each ticket stores the version it was checked against. Old tickets are never re-judged by new rules.
- Emergency change (for example a notice effective immediately) follows the same flow with a same-day target.
- Yearly refresh: before Shrawan 1, update `params/fy_*.yaml`, review every rule, publish a new MAJOR version.

## 11. Validation at load time

The loader rejects the rule set if: duplicate IDs, unknown check type, bad parameter shape, unknown placeholder, unknown field reference, unknown parameter, missing `wiki_ref` on blocker or major rules, or a `CONFIRM` value in a used parameter (production only). Errors are reported with file, rule ID and line.

## 12. Golden test format

```yaml
# tests/golden/bill/BILL-014/expected.yaml
fail_01.xlsx:
  findings:
    - { rule_id: BILL-014, severity: blocker, location: { cell: F24 } }
pass_01.xlsx:
  findings: []        # with respect to this rule only
```
CI runs each fixture, compares findings for the rule under test, and also runs a **full-pack regression**: a set of fully valid invoices must produce zero Blockers and Majors across the whole rule set.

## 13. Future gates (stubs)

| Gate | First rules to write with seniors |
|------|-----------------------------------|
| `#vat` | Period and due date, sales and purchase register totals tie to ledger, VAT payable computation, credit carry-forward |
| `#tds` | Category to rate mapping, PAN versus non-PAN rate, deposit deadline, payee PAN presence |
| `#ledger` | Debits equal credits, narration present, no duplicate entries, no postings to closed periods, account head allowed |
| `#bank` | Opening and closing tie, unreconciled items aged, cheque register match |
| `#payroll` | Gross to net, social security and tax computation, month and year |
| `#itr` | Schedule totals tie to statements, losses carried forward, advance tax paid |
| `#mail` | Required greeting and sign-off, client name present, attachments mentioned are attached, no internal-only terms |

## 14. Rule authoring checklist (for seniors)

- [ ] One rule checks one thing.
- [ ] Message tells the junior what is wrong in plain words.
- [ ] Fix hint says what to do, with the expected value when possible.
- [ ] Wiki page exists and explains why.
- [ ] Severity chosen using Section 6.
- [ ] Parameters used, not hard-coded numbers.
- [ ] Pass and fail fixtures added.
- [ ] Peer reviewed by another senior.

## 15. Drive Link Gate and Batch Evaluation Contract (Planned M14)

- App-link, email-link, drag/drop, watch-folder, and batch-check requests all call the same Python `TicketService`, selected gate extractor, approved YAML `RuleSet`, and client-scoped `HistoryContext`. n8n only creates/updates intake records and sends the prepared email response.
- A Drive link is only a source locator. Before rules run, the intake service verifies the active staff identity, company email, client membership, requested client code, Drive file ID, and that the file's parent hierarchy is under that client's configured Shared Drive folder. A mismatch is an intake error or a human verification hold; it never changes rule behavior.
- Within-batch duplicate checks compare source SHA-256 and the same client-scoped invoice identity used by `HIST-02`. Show both file rows and retain evidence. A duplicate must not become a second ticket. Existing approved history still comes only from `history_facts` after final approval.
- `NeedsVerification` stays separate from Passed/Failed. After correction, rules rerun on the verified submission and produce a new round on the same non-final ticket. A passing result still requires the existing approval matrix.
- Do not add an AI pass/fail, deadline, sender, Drive-ownership, or approval decision. All trust and identity decisions are deterministic checks against authenticated profile, client membership, Drive metadata, and existing rule inputs.
