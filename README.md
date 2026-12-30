# Statement Studio

A website that converts bank statement PDFs into raw CSV, normalized CSV, and Tally voucher XML. The extractor reads PDF tables; it does not use the example CSVs or XML at runtime.

## Hosting

The review screen includes **Extract another PDF** above the transaction table
and below the downloads. It clears the current statement before the next upload.
Digital PDFs whose borders collapse multiple transactions into one table cell
can be recovered from aligned columns inside that table. Recovery requires the
same ordered date anchors; normal amount and balance validation still applies.

Automatic digital-PDF detection also recognizes semantic header variations,
small unambiguous spelling errors, separate currency-unit rows, reordered
columns and stacked headings in aligned text. For unfamiliar ruled headers,
it can infer debit/credit or explicitly directed amount columns and balances only when one interpretation
fits at least three dated transactions and all successive balance links.
Explicit header meanings constrain inference. Ambiguous alternatives are
rejected, and headerless continuation tables retain the previously detected
schema. These features reduce the need for bank-specific adapters but do not
certify every bank layout. Automatic OCR is available separately as described below.

The Streamlit Community Cloud entrypoint is **`cloud/app.py`**. It includes text parsing and OCR for all 12 bank choices, editable review, ledger mapping, and the same CSV/Tally XML exports. See [DEPLOYMENT.md](DEPLOYMENT.md). The hosted website processes uploads on its server; the application does not retain statement files. The demonstration uses invented transactions. Private PDF/CSV/XML fixtures and personal images are excluded from Git and Docker. The original HTML interface and Render Docker configuration remain available.

## Run on this computer

```powershell
cd D:\AAKASH
.\start.ps1
```

Open **http://127.0.0.1:8000**. Keep the terminal running. Stop with Ctrl+C.

The launcher uses the available Codex Python runtime when it includes pdfplumber, otherwise your installed Python. On another machine, install Python 3.11 or later, then:

```sh
python -m pip install -r requirements.txt
python server.py
```

## Workflow

1. Choose your bank, **Auto-detect bank**, or **General (Experimental)**. For digital PDFs choose text extraction. For scans choose **Scanned PDF (OCR)** and **Automatic (any bank, experimental)**; no bank template is required. Named banks also offer **Selected bank layout** as a fallback. Upload a PDF, or try the invented demonstration. Password-protected PDFs accept a password in the upload panel.
2. Review the balances, transaction counts, receipt and payment totals. Search, filter, and paginate. Click a narration to edit it or assign an individual counterparty ledger.
3. Enter the exact bank and default counterparty ledger names from your Tally company.
4. Download the raw CSV, normalized CSV, or Tally XML. Every export includes all transactions, regardless of preview filters.
5. Back up the Tally company, ensure the named ledgers exist, and import the XML through Tally's voucher import option. Review the import results. Re-importing the same statement can create duplicates.

## Supported input and limits

- The supplied **ICICI eight-column layout** remains verified against all 960 real transactions and the target XML. The supplied **IndusInd seven-column layout** is also verified against its 1,064 transactions across 90 pages, including separate reference/cheque columns and cross-page narration continuations.
- The supplied **Central Bank of India layout** is verified against 397 transactions across 9 pages, including Post Date/Value Date and Account Description headers. Its two printed `0.0` balance placeholders are resolved only when both neighboring balances agree; raw CSV retains the source values and warnings identify both rows.
- The supplied **Bank of Baroda layout** is verified against 165 transactions across 5 pages. A header-derived row-band adapter reads vertically centered amounts and carries the detected columns onto headerless continuation pages.
- The added **Union Bank of India** password-protected layout (568 transactions), **Canara Bank** text layout (162), **Punjab National Bank** mPassbook layout (798), and **Bank of India** layout (870) are verified with running-balance and export regressions. PNB newest-first entries are reordered; headerless continuation pages and cross-page narrations are retained. Union amounts accept parenthesized `(Dr)` / `(Cr)` indicators. Enter protected-file passwords in the upload panel; passwords are not stored.
- Canara prints one negative-signed UPI reversal in the deposit column. It becomes a Receipt only when both neighboring balances confirm that increase; raw CSV retains the printed sign and a warning identifies the row. Bank of India contains five source entries dated after its header period; their printed dates are retained and flagged. Its logo is an image, so explicitly select **Bank of India** to label the output.
- A **bank-independent automatic parser** also supports ruled tables and unruled PDFs with aligned columns. It recognizes Date/Txn Date/Tran Date/Posting Date; Narration/Particulars/Description/Remarks; Debit/Credit, Withdrawal/Deposit or Paid Out/Paid In; and Balance/Closing Balance/Running Balance. A single Amount column must have an explicit Dr/Cr indicator (suffix or separate column); unsigned positive amounts are rejected as ambiguous.
- Header variations commonly associated with HDFC, SBI, Axis, Kotak and other banks have synthetic PDF test coverage. These are pattern tests, **not validation of actual statements from those banks**. Actual support depends on the columns and layout, not just the bank name. Additional real bank PDFs are needed to verify further templates. Automatically detected layouts display a review notice.
- Dates accept day-first numeric or English month names and ISO dates. Newest-first statements are reversed into posting order. Wrapped narrations and reference continuations are joined. If printed dates contain exceptions, the converter accepts a posting sequence only when running balances establish its direction unambiguously; original dates are retained and a warning is shown.
- **Scanned layouts for all 12 listed banks:** OCR column maps now include scanned versions of the eight supplied ICICI, IndusInd, Central Bank, Bank of Baroda, Canara, Union Bank, PNB and Bank of India text layouts. First and continuation pages are exercised using rasterized copies of the supplied PDFs. These checks do not certify arbitrary scans or other templates from the same banks. Existing public HDFC, SBI, Axis, Kotak and Canara profiles remain available.
- **Public scanned examples:** optional local OCR review profiles are available for the downloaded public statement copies in `samples/public/statements/`. These produce editable drafts, not certified automatic extractions. The blurry SBI scan in particular has unreadable dates and figures. Correct all OCR fields from the PDF; export requires valid fields, reconciled successive balances and review confirmation. No claim is made that arbitrary layouts from these banks work automatically.
- Other irregularly positioned text or unrecognized layouts still need a dedicated adapter. No parser can promise every bank template without examples.
- Maximum PDF size: 20 MB; maximum text-PDF length: 200 pages. Local OCR is limited to 12 statement pages. Use the prepared statement-only copies rather than full public reports.
- Opening balance (B/F) and summary/total rows are excluded from vouchers. Balance checks use the Dr/Cr sign; unsigned balances in automatic layouts are treated as positive. Normalized CSV closing balances follow the unsigned format in the supplied example. Separate reference and cheque values are retained internally. To preserve the raw CSV columns, `Chq.No.` contains the cheque number, the reference when no cheque is present, or `cheque / Ref: reference` when both exist. The verified ICICI adapter checks statement totals; automatic layouts check running balances and require manual verification of statement totals.
- Deposits become Receipt vouchers; withdrawals become Payment vouchers. Each voucher contains equal and opposite entries for the bank ledger and counterparty ledger.
- Sweep transactions and ambiguous amount rows stop conversion rather than guessing. Missing tables, missing opening balances, and reconciliation differences appear as review warnings.
- Edited narrations appear in normalized CSV and XML. Raw CSV preserves the extraction. Per-transaction ledger assignments appear in XML; the normalized CSV keeps the exact five-column sample schema.
- XML mirrors the supplied example. It has not been imported into a live Tally installation here. It does not create ledger masters or include automatic duplicate detection.

## Local OCR setup and review

**Automatic OCR (experimental)** locates header geometry and dated row bands
from OCR boxes rather than fixed bank coordinates. It uses flexible and stacked
headings, and can infer unfamiliar columns when one running-balance model fits.
It reads rendered pixels even if the input PDF contains selectable text. The
output is always an editable draft. Missing dates, unreadable money, uncertain
financial text, boundary overlaps and extra sweep values remain flagged; OCR
does not substitute guessed digits. Pages without identifiable columns or rows
stop conversion instead of being silently omitted. An earlier page's columns
may be reused on a headerless continuation, with an explicit review notice.

Use clear, upright, statement-only scans with readable headings. Blurry,
overlapping or complex report pages may still require the selected-bank
profile or a clearer source. Generic OCR is not a guarantee for every scan.

Install the optional OCR dependencies using the same Python interpreter as the server:

```sh
python -m pip install -r requirements-ocr.txt
```

On this computer OCR packages were installed in the project-local `.deps/` directory for the bundled Python used by `start.ps1`. The OCR module loads that location when present. Models are included in the RapidOCR package; statement contents are never sent to an external service.

1. Select **Scanned PDF (OCR)** and automatic layout detection. If it cannot identify the layout, choose a named bank and **Selected bank layout** as a fallback.
2. Check the row count and compare every field with the original PDF. Click a narration to edit date, type, amount, balance, narration and counterparty ledger. The raw CSV retains the initial reading.
3. For Axis's two source periods, use **Sort by printed date** after correcting dates and check the same-day ordering. Running-balance checks reject an inconsistent order.
4. Correct all validation errors. Confirm the review checkbox only after checking the complete PDF, including the first balance and any missing rows. A matching balance chain cannot prove OCR narration or date accuracy.
5. Download normalized CSV and Tally XML. Raw CSV is available even while the OCR draft is unresolved.

The five original reports and statement copies are listed in [samples/public/README.md](samples/public/README.md), with source URLs and source page ranges in `SOURCES.json`. Scanned statement profiles produce review drafts, including scans of the eight fixture-verified text layouts. The downloaded SBI scan cannot be certified automatically because the source is too blurry; obtain a clearer bank copy before relying on its figures.

## Privacy and deployment

The server binds only to 127.0.0.1. Uploaded PDFs and conversion results are processed in memory and not saved by the web server. The browser retains the current result until a new statement is started or the page is closed. Downloads are saved by your browser. No external services, analytics, fonts, or AI APIs are used.

This is a working local application. Public or multi-user deployment requires a production web server, authentication, HTTPS, isolation, resource limits, and appropriate data retention policies. The HTTP server intentionally does not expose files from the project folder.

## Validation

```sh
python -m pip install -r requirements-dev.txt
python -m unittest -v
```

The regression tests extract the real 59-page PDF and compare all 960 rows and every column with both supplied CSV files. They compare the complete XML tree with the supplied XML, verify every voucher balances, and exercise custom ledger names, XML escaping, and invalid inputs.

Additional tests generate PDFs in memory for multiple header variants, tables with and without borders, combined amount columns, date formats, debit balances, newest-first ordering, narration continuations, and invalid or ambiguous rows. The IndusInd PDF is covered by real-document regression tests. Its slash-prefixed balance on page 49 is resolved only when the previous and next transactions independently confirm the same signed value; the raw CSV retains the printed value and a review warning is shown. Missing or inconsistent neighboring balances stop conversion. Other unprovided bank templates remain unverified.

Central Bank and Bank of Baroda regression tests independently count paired posting/value dates on every source page, verify every successive balance and generated voucher, and exercise placeholder-balance rejection.

Generated exports are in `output/`, with separate folders for the added bank statements.

The four newly supplied statements have regression coverage for counts, totals, balance chains, source anomalies, unchanged CSV headers, and balanced XML vouchers. To include the encrypted Union fixture, set `STATEMENT_PDF_PASSWORD` in your test environment; otherwise that fixture is omitted. Bank-selection tests cover General mode, conflicting selections, and the supported-bank list.

All 12 named bank choices offer their existing OCR profiles alongside automatic OCR. Canara recognizes both its supplied five-column layout and the older public eight-column scan. OCR reads pixels even when the upload has a text layer; it never substitutes the example CSVs. Parenthesized Union directions, PNB direction columns, debit balance signs, and newest-first ordering are handled. Unreadable directions, negative reversal amounts, sweep values, low-confidence financial fields and balance breaks require correction. Auto-detect and General now accept automatic OCR. Direct JPG/PNG uploads are not included. The 12-page OCR limit still applies.
