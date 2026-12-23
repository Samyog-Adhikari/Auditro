# OCR_PIPELINE: From Any File to a Checkable Submission

Version 0.2 | Used by: `ARCHITECTURE.md` (ingest and extract modules), `TRD.md`, `RULES.md`

## 1. Purpose and principles

Juniors will send PDFs, scans, phone photos, Excel files and other formats. The Gate must read all of them, decide which module they belong to, extract structured data, run the rules and produce outputs, at any hour.

1. **Local only.** OCR runs locally on the staff laptop inside the `auditro.exe` worker thread using Tesseract 5. No document image or raw OCR text is sent to an external OCR vendor or generative AI service.
2. **Deterministic.** Same file and same configuration give the same text and the same extraction. No generative model is used anywhere.
3. **Evidence-carrying.** Every extracted value keeps its source: file, page, box coordinates, raw text and confidence.
4. **Confidence-aware.** The Gate never pretends OCR is perfect. Low-confidence values are verified by a human before rules can fail or pass on them.
5. **One output model.** Excel template, native PDF and scanned image all end as the same typed `Submission`, so rules do not care where data came from.
6. **Fail safe.** Unreadable input gets a helpful reply, never a silent drop or a guessed value.

**What "no AI" means here (needs partner confirmation):** Tesseract 5 recognises characters with a small neural network (LSTM). It is a classic recogniser, runs offline and is not generative. If the firm defines "no AI" to exclude even this, only native-text PDFs and Excel can be supported, and scans or photos cannot.

## 2. Supported inputs

| Input | Detection | Route |
|-------|-----------|-------|
| `.xlsx`, `.xls`, `.csv` | Magic bytes and extension | Direct parse (named ranges if the official template, else table detection). No OCR |
| `.pdf` with text layer | `pdfplumber` finds text per page | Text and table extraction. No OCR |
| `.pdf` scanned | No or little text per page | Rasterise at 300 dpi, preprocess, OCR |
| `.pdf` mixed | Per-page decision | Native pages direct, scanned pages OCR |
| `.jpg`, `.jpeg`, `.png`, `.tif`, `.tiff`, `.webp`, `.bmp` | Magic bytes | Preprocess, OCR |
| `.heic` (phone photos) | Magic bytes | Convert with `pillow-heif`, then as image |
| `.docx` | Magic bytes | `python-docx` text and tables. Embedded images go to OCR |
| `.doc`, `.odt`, `.ods`, `.xls` legacy | Magic bytes | Convert with headless LibreOffice in the sandbox, then as above |
| Google Docs, Sheets, Slides | Drive MIME type | Export to `.docx`, `.xlsx`, `.pdf` via Drive API, then as above |
| `.zip` | Magic bytes | Bounded extraction (max 50 files, 100 MB expanded, no nesting beyond 1 level), then each file |
| Anything else, `.xlsm`, executables, encrypted files | | Rejected with a reply explaining accepted types. Password-protected PDF triggers a request for an unprotected copy |

Limits (configurable): 25 MB per file, 50 pages per ticket, 100 megapixels per image, 120 seconds per page.

## 3. Pipeline stages

```mermaid
flowchart TB
    A[File received\nmail or Drive] --> B[Fetch + pin\nhash, revision]
    B --> C[Security checks\nWindows Defender CLI, magic bytes, size, macros, bombs]
    C -->|fail| X1[Reject + reply]
    C --> D[Normalise\nconvert, split pages, export Google docs]
    D --> E{Page has text layer?}
    E -->|yes| F[Native text + tables]
    E -->|no| G[Preprocess images]
    G --> H[OCR Tesseract\nTSV words, boxes, confidence]
    H --> I{Confidence OK?}
    I -->|no| G2[Retry with alternate preprocessing\nand page modes]
    G2 --> H
    I -->|yes| J[Layout analysis\nlines, blocks, tables]
    F --> J
    J --> K[Classify document type\nkeyword scoring]
    K -->|ambiguous| X2[Unrouted queue\nsubmitter picks gate]
    K --> L[Field extraction\nprofile, anchors, regex]
    L --> M[Self-checks\narithmetic, formats]
    M --> N[Per-field confidence]
    N --> O{All required fields confident?}
    O -->|no| P[Needs verification\nhuman confirms]
    O -->|yes| Q[Submission model]
    P --> Q
    Q --> R[Rule engine + history]
```

## 4. Preprocessing (images and scanned pages)

Applied with OpenCV (headless), Pillow and NumPy:

1. Rotate using Tesseract orientation detection (0, 90, 180, 270).
2. Page detection and perspective correction for phone photos (largest quadrilateral contour).
3. Deskew by projection profile or Hough lines.
4. Normalise resolution to about 300 dpi.
5. Grayscale, denoise (non-local means or median), shadow removal (background division).
6. Adaptive threshold (Sauvola or Otsu) for text; keep a grayscale copy.
7. Remove borders and punch-hole marks.

**Multi-pass strategy:** run pass 1 with the default profile. If mean word confidence for the page is below threshold, run pass 2 with an alternate profile (different threshold, scale 1.5x, different page segmentation mode). Keep the pass with the higher confidence. Record which pass was used.

## 5. OCR engine configuration

- Engine: Tesseract 5 with `tessdata_best` models for English (`eng`) and Nepali (`nep`). Run `eng+nep` on pages that contain Devanagari, `eng` otherwise.
- Output: TSV (word text, bounding box, confidence, block and line IDs) and optional hOCR.
- Page segmentation: `--psm 6` (uniform block) for invoices, `--psm 4` for column documents, `--psm 11` for sparse text. Engine mode `--oem 1`.
- Scanned PDFs and images: the local pipeline adds an invisible OCR text layer to O5. The current PyMuPDF writer creates a searchable PDF but does not convert or validate PDF/A; PDF/A conversion remains open under M13-T1.
- Submitted documents are stored in the private Supabase Storage bucket defined by migration `0019`. OCR page text, word confidence/bounds, optional normalized page images, and extracted field metadata are linked to the ticket round. Ticket Review loads those records and re-runs `TicketService` after a reviewer edits fields; the result is saved as a new round so prior findings remain available.
- Numeric zones: restrict to digits and punctuation with a character whitelist when a layout profile marks a zone numeric.
- Devanagari digits (०-९) are normalised to ASCII digits. The raw text is kept.
- Common confusions (O and 0, l and 1, S and 5, B and 8) are corrected **only** inside fields typed numeric, and only if the corrected value passes the field validator (for example PAN is 9 digits).
- Engine interface is pluggable (`OcrEngine` protocol). A second engine can be added later for comparison. It is off by default.

**Known limits:** handwriting, heavy stamps over text, faded thermal receipts, low-resolution photos and mixed Devanagari and Latin in one line reduce accuracy. These are surfaced as low confidence, not hidden.

## 6. Layout analysis and tables

- Native PDF: `pdfplumber` table finding with explicit and text strategies.
- Scans: detect ruled tables with OpenCV morphological line detection, build a cell grid, OCR each cell. For unruled tables, cluster word boxes by x-position into columns and by y-position into rows.
- Output of this stage: ordered lines, blocks, and tables with cell coordinates.

## 7. Document classification (which module)

Order of precedence:

1. Explicit routing: hashtag in the email subject or body, or the Drive subfolder name (`Inbox/bill/`).
2. Rule-based classifier on OCR text if no explicit route.

Classifier is keyword scoring, not machine learning:

| Document type | Strong signals (weight 3) | Supporting signals (weight 1) |
|---------------|---------------------------|-------------------------------|
| Invoice (`#bill`) | "Tax Invoice", "Invoice No", "Bill No", "कर बिजक" | "Buyer", "PAN", "Total", "VAT", "Qty", "Rate" |
| VAT return (`#vat`) | "VAT Return", "Value Added Tax", "मूल्य अभिवृद्धि कर" with "Return" | "Taxable sales", "Input tax" |
| TDS (`#tds`) | "TDS", "Tax Deducted at Source", "Withholding" | "Payee", "Section" |
| Bank statement (`#bank`) | "Statement of Account", "Opening Balance", "Closing Balance" | "Debit", "Credit", "Cheque" |
| Ledger (`#ledger`) | "Ledger", "Trial Balance", "Journal" | "Dr", "Cr", "Narration" |

Nepali keywords must be reviewed with native-speaking staff. Keyword lists live in a parameter file, versioned like rules.

Decision: top score at least the minimum and at least 1.5x the second score, else the file goes to the **Unrouted** queue. The submitter sees a prompt in the desktop app (or email reply if submitted via `n8n`) with the closest candidates and picks one.

## 8. Field extraction

Three strategies run in order and their candidates are scored:

1. **Layout profile** for a known client or vendor: named zones (page, box as percent of page) per field. Created by a senior once from a sample inside the desktop app, then reused deterministically.
2. **Anchor and proximity rules:** find a label ("Invoice No", "Date", "मिति", "PAN", "Total") and take the value to the right or below, within distance limits.
3. **Pattern search** over full text: PAN 9 digits, BS date patterns, amounts with lakh-style commas.

Each candidate stores `value`, `page`, `bbox`, `raw_text`, `ocr_conf`, `method`. The winner is the highest scoring valid candidate. Conflicting valid candidates (two different totals) lower confidence and are flagged.

Example profile:

```yaml
profile: vendor-xyz-invoice
match:
  any_text: ["XYZ Suppliers Pvt Ltd"]
fields:
  invoice_no:   { page: 1, box: [0.62, 0.08, 0.95, 0.12], type: string, pattern: '^\d{3,8}$' }
  invoice_date: { page: 1, box: [0.62, 0.12, 0.95, 0.16], type: date_bs }
  grand_total:  { page: 1, box: [0.70, 0.82, 0.95, 0.87], type: money, whitelist: '0-9.,' }
table:
  page: 1
  box: [0.05, 0.30, 0.95, 0.78]
  columns: { description: [0.0, 0.5], quantity: [0.5, 0.62], rate: [0.62, 0.8], amount: [0.8, 1.0] }
```

## 9. Self-checks and confidence

Before rules run, extraction validates itself:

- Format: PAN is 9 digits, BS date valid, amounts parse as `Decimal`.
- Arithmetic: line `quantity * rate` equals `amount`, lines sum to subtotal, subtotal plus VAT equals total. Agreement raises confidence in all involved fields. Disagreement lowers it and often points to the misread digit.
- Cross-source: invoice number and total also found in the PDF text layer or a second OCR pass.

**Per-field confidence** (0 to 1) is a fixed formula: mean OCR word confidence, times a format validity factor, plus bonuses for arithmetic agreement and multi-source agreement, capped at 1. The formula and thresholds are in parameters and tuned on the accuracy corpus.

| Confidence | Treatment |
|------------|-----------|
| 0.90 or higher | Accepted |
| 0.70 to below 0.90 | Accepted, marked unverified, shown in the verification screen as "check" |
| Below 0.70, or required field missing | Must be verified by a human |

## 10. Human verification

When any required field needs verification, ticket status becomes `NeedsVerification` and the submitter gets a link. The screen shows each page image with boxes, the extracted value, and an editable field. Rules:

- Original OCR value and corrected value are both stored. Every edit is audit logged with user and time.
- Senior review sees an "Edits since OCR" panel: count of edits and which rules they affect.
- A correction that turns a failing rule into a passing one is highlighted for the senior.
- Corrections are offered as "save as layout profile" for repeat vendors.
- The same file hash reuses earlier OCR and verified values, so work is never repeated.

## 11. Outputs

| Code | Output | Format | Produced when |
|------|--------|--------|---------------|
| O1 | Findings reply | Email thread, plain text and HTML | Every round |
| O2 | Findings report | PDF | Every round, saved to Drive |
| O3 | Extracted data workbook | XLSX (header, lines, confidence, source page) | Every round |
| O4 | Annotated source | PDF or PNG with boxes and rule IDs on the failing values | When findings have locations |
| O5 | Searchable copy | PDF with invisible text layer; PDF/A conformance not yet provided | When the source was scanned |
| O6 | Gate certificate | One-page PDF: ticket, rounds, rule version, file hashes, approvals | On final approval |
| O7 | Gate-specific outputs | For example VAT worksheet, bank reconciliation sheet | Added per gate |

All outputs are named `<ticket>_R<round>_<type>.<ext>` and written to the client's `GateOutput` folder in Drive (see `DRIVE_INTEGRATION.md`). Generated with `reportlab`, `openpyxl`, `pypdf` and Pillow.

## 12. Failure handling

| Situation | Behaviour |
|-----------|-----------|
| Virus or macro found | Reject, alert admin, do not process |
| Password-protected or corrupt file | Reply asking for an unprotected copy |
| OCR confidence very low on all pages | Reply with image-quality tips: flat page, even light, full page in frame, scan at 300 dpi |
| Handwritten content detected (very low word confidence with long strokes) | Mark as unsupported for auto-check, route to senior manual review |
| Classifier unsure | Unrouted queue |
| Page limit exceeded | Reply asking to split |
| Worker crash or timeout | Task retried up to 3 times, then ticket `Error`, admin alerted, submitter told it is being handled |

## 13. Performance and isolation

- OCR runs in a background `QThreadPool` worker inside `auditro.exe` (keeping the UI responsive) with strict per-page timeouts (`OCR_PAGE_TIMEOUT_S`), pixel limits, and subprocess isolation (`CREATE_NO_WINDOW`).
- Concurrency capped at half the CPU cores (or 2 workers max). Planning figure for sizing is 3 to 6 seconds per page per core, to be measured in the spike.
- OCR results cached in Supabase `ocr_pages` by file SHA-256.
- Target: 10-page submission completes local OCR in 1–2 minutes on a modern laptop.

## 14. Accuracy programme (mandatory before pilot)

1. Collect 200 or more real documents (anonymised or kept inside the secure server) across clients: clean PDFs, scans, phone photos, Nepali and English.
2. Label ground truth for the fields each gate needs.
3. Measure field-level accuracy per document type and per capture type.
4. Proposed acceptance targets, to be validated in the spike: invoice number 95 percent, PAN 98 percent, date 95 percent, grand total 97 percent after arithmetic cross-check, line amounts 95 percent.
5. Run the corpus in CI so any change to preprocessing or extraction is measured. Regressions block merge.

If targets are not met for a capture type (for example dim phone photos), the Gate still works, but verification is required more often. The spike result decides the real workload.

## 15. Libraries

`pytesseract` or direct Tesseract CLI, `ocrmypdf`, `pypdfium2` (rasterisation, permissive licence), `pdfplumber`, `opencv-python-headless`, `Pillow`, `pillow-heif`, `numpy`, `rapidfuzz`, `python-docx`, `openpyxl`, `reportlab`, `pypdf`, LibreOffice headless (optional for legacy `.doc`/`.xls`), Windows Defender CLI (`MpCmdRun.exe`). Avoid AGPL libraries in the core unless the firm accepts the licence.

## 16. M14 Online, Batch, and Watch-folder Intake

### 16.1 Drive Link Sources

The existing safety → normalize → classify → extract → confidence → rules pipeline remains canonical. A desktop-pasted link and a gate-mailbox link are only alternate ways to locate a Drive source; neither is a separate parser or rules path.

1. Accept only canonical `drive.google.com` and `docs.google.com` links. Parse the file ID; reject arbitrary hosts, malformed IDs, public-only access, folders, shortcuts that cannot be resolved safely, and unsupported MIME types. Desktop links use per-user PKCE OAuth; mail requests use the worker's protected automation credential.
2. Resolve metadata through the authorized Drive API. Check the file parent chain against the selected client's configured Shared Drive folder, then pin `fileId`, revision, checksum, modified time, name, MIME type, size, and local SHA-256 before reading content.
3. Export Google Docs/Sheets/Slides to an allowed source type and route through the documented normalization path. Gate the export against size/page limits and the source hash.
4. Apply the same active-user, client membership, client-code, file-safety, OCR confidence, and deterministic rule checks for app and email entry.
5. Return safe intake error codes for invalid links, denied access, wrong client/folder, unsupported content, unsafe files, and worker errors. Do not include private Drive URLs or source contents in an email.

Migration `0028` records Drive check/download/upload/revision-check events through an authenticated RPC. Ticket Review compares the saved Drive revision and MD5 with current client-folder metadata and warns if they changed or cannot be checked. GateOutput uploads create new files under the selected client folder; a retry skips outputs already completed in the current upload attempt.

The email worker stores a verification-needed state when required extracted fields fall below threshold. Corrections in the desktop verification view rerun the rules and append a new round to the same non-final ticket; approval remains a separate senior/partner action.

### 16.2 Batch Checking and Watch Folders

- A batch contains at most 50 files. Each item is safety-checked and processed by the normal pipeline, with independent progress, findings, and failure state. Hash and extracted client/invoice identity checks identify duplicate rows before duplicate tickets can be submitted.
- Cross-file duplicates are displayed in the batch result and use existing duplicate rule semantics. They do not write to approved history until the underlying ticket is fully approved.
- A watched folder detects stable files with a debounce window, then dispatches through the same asynchronous file worker. A file arrival can offer a check or add it to the current batch; it never submits or approves automatically.
- File watcher events and Drive polling are idempotent by file hash/request key. Repeated notifications cannot create repeated checks, requests, tickets, or rounds.
