"""Local OCR drafts for the supplied text layouts and public scanned examples.

OCR never silently authorizes an accounting export. Invalid fields and balance
breaks remain editable drafts until a person checks them against the source.
"""
import io
import re
import sys
import threading
from decimal import Decimal
from pathlib import Path
from statistics import median

from converter import money, RAW_FIELDS

PROFILES = {
    'hdfc': ('HDFC Bank', [.075, .185, .30, .405, .50, .64, .79, .96], ['date', 'description', 'reference', 'value_date', 'debit', 'credit', 'balance'], .33),
    'sbi': ('State Bank of India', [.155, .25, .515, .605, .665, .715, .785, .87], ['date', 'description', 'reference', 'branch', 'debit', 'credit', 'balance'], .355),
    'axis': ('Axis Bank', [.09, .188, .475, .565, .67, .775, .855, .95], ['date', 'description', 'cheque', 'value_date', 'debit', 'credit', 'balance'], .30),
    'kotak': ('Kotak Mahindra Bank', [.10, .245, .335, .545, .685, .785, .89], ['date', 'value_date', 'description', 'reference', 'amount', 'balance'], .32),
    'canara': ('Canara Bank', [.02, .19, .285, .40, .59, .69, .80, .91, .99], ['date', 'value_date', 'reference', 'description', 'branch', 'debit', 'credit', 'balance'], .745),
}
_ENGINE = None
_LOCK = threading.Lock()


def _engine():
    global _ENGINE
    if _ENGINE is None:
        local = Path(__file__).parent / '.deps'
        if local.exists() and str(local) not in sys.path:
            sys.path.insert(0, str(local))
        try:
            from rapidocr_onnxruntime import RapidOCR
        except ImportError as exc:
            raise ValueError('Local OCR is not installed. Install requirements-ocr.txt with the same Python used to start the server.') from exc
        _ENGINE = RapidOCR(use_cls=False, intra_op_num_threads=2, inter_op_num_threads=2)
    return _ENGINE


def _number(text, blank=False):
    from statement_parser import numeric
    value = text.strip().replace('，', ',').replace('：', ':')
    if value in ('', '-', '—'):
        return '' if not blank else '0.00'
    try:
        return str(abs(numeric(value)[0]))
    except ValueError:
        return value  # Never replace unreadable money with zero.


def _date(text):
    from statement_parser import parse_date
    value = re.sub(r'\s+', '', text)
    value = re.sub(r'\d{1,2}:\d{2}.*$', '', value)
    try:
        return parse_date(value)
    except ValueError:
        return value


def validate_ocr_rows(rows, opening=None):
    """Return errors without inferring or changing dates or money."""
    from statement_parser import parse_date
    errors = []
    previous = None if opening in (None, '') else money(opening)
    for index, row in enumerate(rows, 1):
        try:
            parse_date(row['date'])
            amount, closing = money(row['amount']), money(row['closing'])
            if amount <= 0 or closing < 0:
                raise ValueError('Amount must be positive and balance magnitude nonnegative.')
            if row['voucher_type'] not in ('Receipt', 'Payment') or row['balance_side'] not in ('Cr', 'Dr'):
                raise ValueError('Choose a valid voucher type and balance side.')
            signed = closing * (-1 if row['balance_side'] == 'Dr' else 1)
            if previous is not None:
                expected = previous + (amount if row['voucher_type'] == 'Receipt' else -amount)
                if expected != signed:
                    errors.append(f'Entry {index}: running balance does not reconcile. Check the source amount, type, balance, and ordering.')
            previous = signed
            if not row['description'].strip():
                errors.append(f'Entry {index}: narration is missing.')
            if row.get('ocr_financial_issue') and not row.get('ocr_corrected'):
                issue = row['ocr_financial_issue']
                detail = issue if isinstance(issue, str) else 'OCR found values in both debit and credit.'
                errors.append(f'Entry {index}: {detail} Review and save the correct fields from the PDF.')
        except (ValueError, KeyError, TypeError):
            errors.append(f'Entry {index}: unreadable or invalid date, amount, or balance. Edit it from the PDF.')
            previous = None
    return errors


def _draft_result(rows, raw, bank, page_count, warnings):
    from statement_parser import parse_date
    for row in rows:
        for field in ('amount', 'closing'):
            try:
                row[field] = str(money(row[field]))
            except (ValueError, KeyError):
                pass
        try:
            row['date'] = parse_date(row['date'])
        except (ValueError, KeyError):
            pass
    def total(kind):
        try:
            return str(sum((money(t['amount']) for t in rows if t['voucher_type'] == kind), Decimal('0.00')))
        except ValueError:
            return None
    try:
        closing = str(money(rows[-1]['closing']) * (-1 if rows[-1]['balance_side'] == 'Dr' else 1))
    except ValueError:
        closing = None
    errors = validate_ocr_rows(rows)
    notes = ['OCR import: check every date, narration, amount, voucher type, and balance against the PDF. OCR can omit or misread text even when arithmetic matches.', 'Opening balance is not independently verified for this OCR import. Confirm the first entry and total row count against the PDF.'] + warnings + errors
    return {'metadata': {'bank': bank, 'account': '', 'holder': '', 'pages': page_count, 'count': len(rows), 'opening': None, 'closing': closing, 'payments': total('Payment'), 'receipts': total('Receipt'), 'totals_checked': False, 'extraction': 'OCR — review required', 'ocr': True, 'validation_errors': errors}, 'transactions': rows, 'raw': raw, 'warnings': [{'row': None, 'message': n} for n in notes]}


def extract_ocr(data, bank, password=''):
    """Produce editable drafts from bank-specific scanned statement layouts."""
    from known_layout_ocr import LAYOUTS, read_page, posting_order
    from bank_profiles import BANK_PROFILES
    if bank not in PROFILES and bank not in LAYOUTS:
        raise ValueError('Choose one of the available scanned-statement bank layouts.')
    import pypdfium2 as pdfium
    from PIL import ImageOps
    label, edges, fields, fallback_header = PROFILES.get(bank, (BANK_PROFILES[bank]['name'], [], [], 0))
    transactions, raw, warnings = [], [], []
    known_layout = bank in LAYOUTS
    with _LOCK:
        engine = _engine()
        try:
            document = pdfium.PdfDocument(data, password=password or None)
        except pdfium.PdfiumError as exc:
            raise ValueError('Cannot open this PDF for OCR. Check the file and its password.') from exc
        if len(document) > 12:
            document.close()
            raise ValueError('Local OCR accepts up to 12 statement pages at a time. Extract the statement pages from a larger report first.')
        page_count = len(document)
        try:
            for page_no in range(1, page_count + 1):
                page = document[page_no-1]
                bitmap = page.render(scale=(2400 if bank in LAYOUTS else 1800)/max(page.get_size()))
                image = ImageOps.autocontrast(bitmap.to_pil().convert('RGB'), cutoff=1)
                width, height = image.size
                results, _ = engine(image, use_cls=False)
                words = []
                for box, text, confidence in results or []:
                    x = sum(p[0] for p in box)/4
                    y = sum(p[1] for p in box)/4
                    words.append({'box': box, 'text': text, 'x': x/width, 'y': y/height, 'confidence': confidence})
                if bank == 'canara' and page_no == 1 and any(re.sub('[^a-z]', '', w['text'].lower()) in ('datetime','dateandtime') for w in words):
                    known_layout = False
                if known_layout and read_page(words, bank, page_no, transactions, raw, warnings):
                    bitmap.close(); page.close(); continue
                header_keys = {'hdfc': ('debitamount', 'creditamount'), 'axis': ('trandate',), 'kotak': ('transactiondate',), 'canara': ('datetime',), 'sbi': ()}[bank]
                header_words = [w for w in words if re.sub('[^a-z]', '', w['text'].lower()) in header_keys]
                header = min((w['y'] for w in header_words), default=fallback_header)
                stop_keys = ('statementsummary', 'endofstatement', 'hdfcbanklimited', 'hdfcbanklimeted', 'transactiontotal', 'closingblance')
                stop_y = min((w['y'] for w in words if re.sub('[^a-z]', '', w['text'].lower()).startswith(stop_keys) and w['y'] > header+.025), default=1)
                slopes = []
                for w in words:
                    b = w['box']; dx = b[1][0]-b[0][0]
                    if dx > 50 and header-.02 < w['y'] < min(header+.5, .95):
                        value = (b[1][1]-b[0][1])/dx
                        if abs(value) < .12:
                            slopes.append(value)
                slope = median(slopes) if slopes else 0
                for w in words:
                    w['row_y'] = w['y']*height - slope*w['x']*width
                anchors = []
                for w in words:
                    text = w['text'].replace(' ', '')
                    looks_like_date = re.match(r'^[\dOGog]{1,2}(?:[-/][A-Za-z0-9]{1,4}[-/][A-Za-z0-9]{0,4}|[A-Za-z]{3}\d{4})', text)
                    if edges[0] < w['x'] < edges[1] and header+.007 < w['y'] < stop_y and looks_like_date and not text.startswith('('):
                        anchors.append(w)
                anchors.sort(key=lambda w: w['row_y'])
                if not anchors:
                    warnings.append(f'Page {page_no}: no OCR transaction anchors detected. Check this page for omitted entries.')
                    bitmap.close(); page.close(); continue
                gaps = [b['row_y']-a['row_y'] for a,b in zip(anchors, anchors[1:])]
                gap = median(gaps) if gaps else height*.035
                bottom_markers = [w['row_y'] for w in words if re.sub('[^a-z]', '', w['text'].lower()).startswith(('statementsummary', 'transactiontotal', 'closingbalance', 'opening')) and w['row_y'] > anchors[-1]['row_y'] + gap*.4]
                end = min(bottom_markers, default=anchors[-1]['row_y'] + gap*1.1)
                for index, anchor in enumerate(anchors):
                    top = anchor['row_y']-gap*.32
                    bottom = anchors[index+1]['row_y']-gap*.32 if index+1 < len(anchors) else end-2
                    cells = {}
                    for field, left, right in zip(fields, edges, edges[1:]):
                        items = sorted([w for w in words if left <= w['x'] < right and top <= w['row_y'] < bottom], key=lambda w:(round(w['row_y']/5),w['x']))
                        cells[field] = ' '.join(w['text'] for w in items)
                    date = _date(anchor['text'])
                    debit, credit = _number(cells.get('debit',''), True), _number(cells.get('credit',''), True)
                    amount = _number(cells.get('amount', '')) if 'amount' in fields else (debit if debit != '0.00' else credit)
                    kind = 'Payment' if 'amount' in fields and cells['amount'].lstrip().startswith('-') or 'amount' not in fields and debit != '0.00' else 'Receipt'
                    closing = _number(cells.get('balance', ''))
                    side = 'Dr' if re.search(r'(?:Dr|\(Dr\))\s*$', cells.get('balance',''), re.I) else 'Cr'
                    description = cells.get('description', '').strip()
                    row = {'date': date, 'description': description, 'voucher_type': kind, 'amount': amount, 'closing': closing, 'balance_side': side, 'page': page_no, 'cheque': cells.get('cheque',''), 'reference': cells.get('reference',''), 'source_balance': cells.get('balance',''), 'ledger': '', 'ocr_source': cells, 'ocr_financial_issue': 'amount' not in fields and debit != '0.00' and credit != '0.00'}
                    transactions.append(row)
                    raw.append(dict(zip(RAW_FIELDS, [date, description, cells.get('cheque') or cells.get('reference',''), amount if kind=='Payment' else '', amount if kind=='Receipt' else '', '', '', cells.get('balance',''), str(page_no), '1' if side=='Dr' else '0'])))
                bitmap.close(); page.close()
        finally:
            document.close()
    if not transactions:
        raise ValueError('No OCR rows found for this layout. Use a clear statement-only PDF and the correct bank selection.')
    if bank in LAYOUTS:
        posting_order(transactions, raw)
    return _draft_result(transactions, raw, label, page_count, warnings)
