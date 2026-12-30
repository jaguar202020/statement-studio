'use strict';
const $ = id => document.getElementById(id);
let selectedFile = null, result = null, page = 1, type = 'all', editingIndex = null, busy = false;
const pageSize = 15;
const inr = value => value === null || value === undefined || String(value).trim() === '' ? 'Review' : Number.isFinite(Number(value)) ? new Intl.NumberFormat('en-IN', {minimumFractionDigits:2, maximumFractionDigits:2}).format(Number(value)) : String(value);
const ocrBanks = new Set(['icici','indusind','central','baroda','canara','union','pnb','boi','hdfc','sbi','axis','kotak']);
const ocrOnlyBanks = new Set(['hdfc','sbi','axis','kotak']);

function updateBankControls(changed = false) {
  const bank = $('bank-select').value;
  $('ocr-mode-option').disabled = false;
  $('ocr-profile-option').disabled = !ocrBanks.has(bank);
  if (!ocrBanks.has(bank) && $('ocr-bank').value === 'profile') $('ocr-bank').value = 'ocr';
  if (changed) $('ocr-bank').value = ocrOnlyBanks.has(bank) ? 'ocr' : '';
  if (bank === 'general') $('bank-support-hint').textContent = 'General (Experimental) detects digital and scanned statement columns without a bank template. Review every entry, row count and balance before export.';
  else if (bank === 'auto') $('bank-support-hint').textContent = 'Automatic detection supports digital PDFs and experimental OCR. Select a named bank only if you need its existing scan profile.';
  else if (ocrOnlyBanks.has(bank)) $('bank-support-hint').textContent = 'This bank has an OCR review profile for the downloaded scan layout. Correct unreadable fields and reconcile balances before confirming an export. Other text layouts are not verified.';
  else if (ocrBanks.has(bank)) $('bank-support-hint').textContent = 'The supplied text layout is verified. For a scanned version, choose Scanned PDF — OCR review below, then check and correct every entry before export.';
  else $('bank-support-hint').textContent = 'Verified against the supplied text statement layout. Other formats from the same bank may still need a separate adapter.';
}

function message(text, kind = '') {
  $('message').textContent = text;
  $('message').className = kind;
  $('message').hidden = !text;
}
function setBusy(value) {
  busy = value;
  $('extract-button').disabled = value || !selectedFile;
  $('example-button').disabled = value;
  $('extract-button').textContent = value ? 'Extracting…' : 'Extract transactions →';
  $('example-button').textContent = value ? 'Reading statement…' : 'Try demonstration →';
  $('dropzone').setAttribute('aria-disabled', String(value));
  $('ocr-bank').disabled = value;
  $('bank-select').disabled = value || !!result;
  $('upload-section').setAttribute('aria-busy', String(value));
}
function chooseFile(file) {
  if (busy || !file) return;
  if (!file.name.toLowerCase().endsWith('.pdf')) return message('Please choose a PDF file.', 'error');
  if (file.size > 20 * 1024 * 1024) return message('The upload limit is 20 MB.', 'error');
  selectedFile = file;
  $('file-title').textContent = file.name;
  $('file-detail').textContent = `${(file.size / 1024).toFixed(0)} KB · Ready to extract`;
  $('extract-button').disabled = false;
  message('');
}
async function extract(example = false) {
  if (busy || (!example && !selectedFile)) return;
  setBusy(true);
  message(!example && $('ocr-bank').value ? 'OCR is reading the scanned pages. This can take several seconds per page; keep this page open.' : 'Detecting transaction columns and checking running balances. Long statements may take a little longer.', 'busy');
  try {
    const headers = {'Content-Type': 'application/pdf'};
    if (!example) headers['X-Statement-Bank'] = $('bank-select').value;
    if (!example && $('ocr-bank').value) {
      headers['X-OCR-Bank'] = $('ocr-bank').value === 'profile' ? $('bank-select').value : 'auto';
    }
    if (!example && $('pdf-password').value) headers['X-PDF-Password'] = $('pdf-password').value;
    const response = await fetch(example ? '/api/example' : '/api/extract', {method:'POST', headers, body: example ? null : selectedFile});
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || 'Could not extract this PDF.');
    result = data;
    if (example) { $('bank-select').value = 'auto'; updateBankControls(); }
    $('ocr-reviewed').checked = false;
    $('pdf-password').value = '';
    page = 1; type = 'all'; $('search').value = '';
    document.querySelectorAll('.filter').forEach(b => b.classList.toggle('active', b.dataset.type === 'all'));
    showReview();
  } catch (error) {
    message(error.message, 'error');
  } finally { setBusy(false); }
}
function showReview() {
  const m = result.metadata;
  $('upload-section').hidden = true;
  $('sample-banner').hidden = true;
  $('review-section').hidden = false;
  $('step1').className = 'step done';
  $('step2').className = 'step current';
  $('step3').className = 'step';
  $('statement-name').textContent = m.holder || `${m.bank}${m.bank === 'Bank statement' ? '' : ' statement'}`;
  $('statement-meta').textContent = `${m.bank}${m.account ? ` · Account ending ${m.account.slice(-4)}` : ''} · ${m.pages} pages${m.extraction ? ` · ${m.extraction}` : ''}`;
  $('stat-count').textContent = m.count.toLocaleString('en-IN');
  const rows = result.transactions;
  $('stat-period').textContent = `${rows[0].date} – ${rows.at(-1).date}`;
  $('stat-receipts').textContent = `₹${inr(m.receipts)}`;
  $('stat-payments').textContent = `₹${inr(m.payments)}`;
  $('stat-closing').textContent = m.closing === null ? 'Needs review' : `₹${inr(Math.abs(Number(m.closing)))} ${Number(m.closing) < 0 ? 'Dr' : 'Cr'}`;
  $('receipt-count').textContent = `${rows.filter(r => r.voucher_type === 'Receipt').length} receipt vouchers`;
  $('payment-count').textContent = `${rows.filter(r => r.voucher_type === 'Payment').length} payment vouchers`;
  $('reconciliation').textContent = result.warnings.length ? `${result.warnings.length} checks need review` : 'Running balances reconciled';
  $('table-count').textContent = m.count;
  $('check-pill').textContent = result.warnings.length ? 'Review required' : '✓ Balances checked';
  $('export-description').textContent = `${m.count.toLocaleString('en-IN')} transactions. Receipt and Payment vouchers. Balanced ledger entries.`;
  $('ocr-review-panel').hidden = !m.ocr;
  $('ocr-error-summary').textContent = (m.validation_errors || []).length ? `${m.validation_errors.length} validation issues need correction before CSV or XML export. Read the warnings above.` : 'No numeric or running balance errors detected. Check the OCR text, first balance, and row count against the PDF, then confirm below.';
  if (result.warnings.length) message(result.warnings.map(w => w.message).join('\n\n'), 'warning');
  else message(`${m.count.toLocaleString('en-IN')} transactions extracted. All running balances${m.totals_checked ? ' and statement totals' : ''} reconcile.`);
  renderRows();
}
function filteredRows() {
  const query = $('search').value.trim().toLowerCase();
  return result.transactions.map((r, index) => ({...r, index})).filter(r => (type === 'all' || r.voucher_type === type) && (!query || `${r.description} ${r.date} ${r.ledger || $('suspense-ledger').value} ${r.amount}`.toLowerCase().includes(query)));
}
function cell(value, className) {
  const td = document.createElement('td'); td.textContent = value;
  if (className) td.className = className;
  return td;
}
function renderRows() {
  if (!result) return;
  const rows = filteredRows(), pages = Math.max(1, Math.ceil(rows.length/pageSize));
  page = Math.min(page, pages);
  const start = (page-1)*pageSize;
  const tbody = $('transactions-body'); tbody.replaceChildren();
  if (!rows.length) {
    const tr = document.createElement('tr'), td = cell('No transactions match your search.', 'empty-row'); td.colSpan = 7; tr.append(td); tbody.append(tr);
  }
  rows.slice(start, start+pageSize).forEach(row => {
    const tr = document.createElement('tr');
    tr.append(cell(row.index + 1), cell(row.date));
    const narrationCell = document.createElement('td');
    const button = document.createElement('button'); button.className = 'transaction-button'; button.setAttribute('aria-label', `Edit transaction ${row.index+1}: ${row.description}`);
    const narration = document.createElement('span'); narration.className = 'narration'; narration.textContent = row.description; narration.title = row.description;
    const ledger = document.createElement('small'); ledger.textContent = row.ledger || $('suspense-ledger').value || 'Suspense Account';
    button.append(narration, ledger); button.addEventListener('click', () => openEditor(row.index)); narrationCell.append(button); tr.append(narrationCell);
    const voucherCell = document.createElement('td'), badge = document.createElement('span');
    badge.className = `voucher-badge ${row.voucher_type === 'Payment' ? 'payment' : ''}`; badge.textContent = row.voucher_type; voucherCell.append(badge); tr.append(voucherCell);
    tr.append(cell(inr(row.amount), 'number'));
    const closing = cell(inr(row.closing), 'number'), side = document.createElement('span'); side.className = 'balance-side'; side.textContent = row.balance_side; closing.append(side);
    tr.append(closing, cell(row.page)); tbody.append(tr);
  });
  $('page-summary').textContent = rows.length ? `Showing ${start+1}–${Math.min(start+pageSize,rows.length)} of ${rows.length.toLocaleString('en-IN')} entries` : '0 entries';
  $('page-number').textContent = `${page} / ${pages}`;
  $('previous-page').disabled = page === 1;
  $('next-page').disabled = page === pages;
}
function openEditor(index) {
  editingIndex = index;
  const row = result.transactions[index];
  $('edit-summary').textContent = `Entry ${index+1} · ${row.date} · ${row.voucher_type} · ₹${inr(row.amount)}`;
  $('edit-description').value = row.description;
  $('edit-ledger').value = row.ledger;
  $('edit-ledger').placeholder = $('suspense-ledger').value || 'Suspense Account';
  $('ocr-edit-fields').hidden = !result.metadata.ocr;
  $('edit-date').value = row.date;
  $('edit-type').value = row.voucher_type;
  $('edit-amount').value = row.amount;
  $('edit-closing').value = row.closing;
  $('edit-side').value = row.balance_side;
  $('edit-dialog').showModal();
}
function reset() {
  result = null; selectedFile = null;
  $('file-input').value = ''; $('pdf-password').value = '';
  $('file-title').textContent = 'Drop your statement here';
  $('file-detail').textContent = 'or click to browse files on your computer';
  $('extract-button').disabled = true;
  $('bank-select').disabled = false;
  $('upload-section').hidden = false; $('sample-banner').hidden = false; $('review-section').hidden = true;
  $('transactions-body').replaceChildren();
  $('step1').className = 'step current'; $('step2').className = 'step'; $('step3').className = 'step';
  message(''); window.scrollTo({top:0, behavior:'smooth'});
}
async function download(format) {
  if (!result) return;
  const bank = $('bank-ledger').value.trim(), suspense = $('suspense-ledger').value.trim();
  if (!bank || !suspense || bank.toLowerCase() === suspense.toLowerCase()) {
    message('Enter distinct bank and default counterparty ledger names before exporting.', 'error');
    $('bank-ledger').focus(); return;
  }
  const buttons = [$('xml-button'), $('csv-button'), $('raw-button')]; buttons.forEach(b => b.disabled = true);
  try {
    const response = await fetch('/api/export', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({format, transactions:result.transactions,raw:result.raw,bank_ledger:bank,suspense_ledger:suspense,ocr_reviewed:$('ocr-reviewed').checked})});
    if (!response.ok) throw new Error((await response.json()).error || 'Export failed.');
    const blob = await response.blob(), url = URL.createObjectURL(blob), link = document.createElement('a');
    const filename = format === 'xml' ? 'tally_bank_import.xml' : `${format === 'raw' ? 'raw' : 'normalized'}-transactions.csv`;
    link.href = url; link.download = filename; document.body.append(link); link.click(); link.remove(); setTimeout(() => URL.revokeObjectURL(url), 10000);
    if (format === 'xml') { $('step2').className = 'step done'; $('step3').className = 'step current'; }
    const reviewNotes = result.warnings.length ? '\n\nReview before import:\n\n' + result.warnings.map(w => w.message).join('\n\n') : '';
    message(`${filename} is ready. ${format === 'xml' ? 'Use the import guide to bring it into your Tally company.' : 'The CSV includes all extracted transactions.'}${reviewNotes}`, result.warnings.length ? 'warning' : '');
  } catch (error) { message(error.message, 'error'); }
  finally { buttons.forEach(b => b.disabled = false); }
}
$('file-input').addEventListener('change', e => chooseFile(e.target.files[0]));
$('bank-select').addEventListener('change', () => updateBankControls(true));
updateBankControls();
$('dropzone').addEventListener('keydown', e => { if (!busy && ['Enter',' '].includes(e.key)) { e.preventDefault(); $('file-input').click(); } });
$('dropzone').addEventListener('click', e => { if (busy) e.preventDefault(); });
for (const event of ['dragenter','dragover']) $('dropzone').addEventListener(event, e => { e.preventDefault(); if (!busy) $('dropzone').classList.add('dragging'); });
for (const event of ['dragleave','drop']) $('dropzone').addEventListener(event, e => { e.preventDefault(); $('dropzone').classList.remove('dragging'); });
$('dropzone').addEventListener('drop', e => chooseFile(e.dataTransfer.files[0]));
window.addEventListener('dragover', e => e.preventDefault()); window.addEventListener('drop', e => e.preventDefault());
$('extract-button').addEventListener('click', () => extract());
$('example-button').addEventListener('click', () => extract(true));
$('new-button').addEventListener('click', reset);
$('converter-nav').addEventListener('click', () => window.scrollTo({top:0,behavior:'smooth'}));
for (const id of ['how-button','guide-nav']) $(id).addEventListener('click', () => $('guide-dialog').showModal());
$('close-guide').addEventListener('click', () => $('guide-dialog').close());
for (const id of ['close-edit','cancel-edit']) $(id).addEventListener('click', () => $('edit-dialog').close());
$('edit-form').addEventListener('submit', async e => {
  e.preventDefault();
  const narration = $('edit-description').value.trim(), ledger = $('edit-ledger').value.trim();
  if (!narration) return $('edit-description').focus();
  if (ledger && ledger.toLowerCase() === $('bank-ledger').value.trim().toLowerCase()) { $('edit-ledger').setCustomValidity('Choose a counterparty ledger different from the bank ledger.'); $('edit-ledger').reportValidity(); return; }
  result.transactions[editingIndex].description = narration; result.transactions[editingIndex].ledger = ledger;
  if (result.metadata.ocr) {
    Object.assign(result.transactions[editingIndex], {date:$('edit-date').value.trim(),voucher_type:$('edit-type').value,amount:$('edit-amount').value.trim(),closing:$('edit-closing').value.trim(),balance_side:$('edit-side').value,ocr_corrected:true});
    $('ocr-reviewed').checked = false;
    try { await revalidateOcr(); }
    catch (error) { message(error.message, 'error'); return; }
  }
  $('edit-dialog').close(); renderRows();
});
async function revalidateOcr(sort = false) {
  const response = await fetch('/api/validate-ocr', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({transactions:result.transactions,raw:result.raw,bank:result.metadata.bank,pages:result.metadata.pages,sort_by_date:sort})});
  const updated = await response.json();
  if (!response.ok) throw new Error(updated.error || 'Could not validate OCR entries.');
  result = updated; showReview();
}
$('edit-ledger').addEventListener('input', () => $('edit-ledger').setCustomValidity(''));
$('search').addEventListener('input', () => { page = 1; renderRows(); });
document.querySelectorAll('.filter').forEach(button => button.addEventListener('click', () => {
  type = button.dataset.type; page = 1;
  document.querySelectorAll('.filter').forEach(b => b.classList.toggle('active', b === button)); renderRows();
}));
$('suspense-ledger').addEventListener('input', renderRows);
$('previous-page').addEventListener('click', () => { page--; renderRows(); });
$('next-page').addEventListener('click', () => { page++; renderRows(); });
$('xml-button').addEventListener('click', () => download('xml'));
$('csv-button').addEventListener('click', () => download('normalized'));
$('raw-button').addEventListener('click', () => download('raw'));

$('sort-ocr').addEventListener('click', async () => { try { $('ocr-reviewed').checked = false; await revalidateOcr(true); } catch (error) { message('Correct all OCR dates to DD/MM/YYYY before sorting. ' + error.message, 'error'); } });

// The hosted service processes uploads on its server; local preview remains local.
fetch('/api/config').then(r => r.ok ? r.json() : {hosted:false}).then(config => {
  if (!config.hosted) {
    $('workspace-location').textContent = 'Local workspace';
    $('processing-note').textContent = 'Statements are processed on this computer. No cloud uploads or account required.';
    $('processing-label').textContent = 'LOCAL PROCESSING';
    document.querySelectorAll('.runtime-edition').forEach(el => el.textContent = 'Local edition');
    $('upload-privacy').textContent = 'Files stay on your computer';
  }
}).catch(() => {});
