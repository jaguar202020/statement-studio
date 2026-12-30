"""Extract bank statements and produce the supplied CSV and Tally schemas."""
import csv
import io
import re
from datetime import datetime
from decimal import Decimal
import xml.etree.ElementTree as ET

import pdfplumber

RAW_FIELDS = ['Date', 'Particulars', 'Chq.No.', 'Withdrawals', 'Deposits', 'Autosweep', 'Reverse Sweep', 'Balance(INR)', 'Page Number', 'Minus']
NORMAL_FIELDS = ['date', 'description', 'voucher_type', 'amount', 'closing']
DATE = re.compile(r'^\d{2}[-/]\d{2}[-/]\d{4}$')


def money(value):
    text = str(value).replace(',', '').strip()
    if not re.fullmatch(r'-?\d+(?:\.\d{1,2})?', text):
        raise ValueError(f'Invalid monetary value: {value!r}')
    number = Decimal(text)
    if not number.is_finite() or abs(number) > Decimal('1000000000000'):
        raise ValueError('Monetary value is out of range.')
    return number.quantize(Decimal('.01'))


def balance(value):
    match = re.fullmatch(r'([\d,]+\.\d{2})\s*(Dr|Cr)', value.strip(), re.I)
    if not match:
        raise ValueError(f'Unrecognized balance: {value!r}')
    amount = money(match[1])
    return amount, -amount if match[2].lower() == 'dr' else amount


def clean(value):
    return ' '.join((value or '').split())


def extract_pdf(data, password='', ocr_bank=None, bank='auto'):
    """Keep the fixture-verified ICICI adapter; detect other layouts by headers."""
    from bank_profiles import BANK_PROFILES, apply_bank_selection
    if bank not in ('auto', 'general') and bank not in BANK_PROFILES:
        raise ValueError('Choose a supported bank or General (Experimental).')
    if ocr_bank:
        if ocr_bank in ('auto','general'):
            from general_ocr import extract_general_ocr
            return apply_bank_selection(extract_general_ocr(data,password),bank)
        if bank == 'general' or bank not in ('auto', ocr_bank):
            raise ValueError('The selected bank must match the local OCR review layout.')
        from ocr_parser import extract_ocr
        return apply_bank_selection(extract_ocr(data, ocr_bank, password), bank)
    try:
        with pdfplumber.open(io.BytesIO(data), password=password or None) as document:
            if not document.pages:
                raise ValueError('The PDF has no pages.')
            if len(document.pages) > 200:
                raise ValueError('Please upload a statement with 200 pages or fewer.')
            first = document.pages[0]
            original_layout = 'ICIC' in (first.extract_text() or '').upper() and any(
                len(t[0]) == 8 and [clean(c) for c in t[0][:2]] == ['Date', 'Particulars']
                for t in first.extract_tables() if t
            )
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError('Cannot open this PDF. Check the file and its password.') from exc
    if original_layout and bank != 'general':
        result = _extract_icici(data, password)
    else:
        from statement_parser import extract_generic
        result = extract_generic(data, password)
    return apply_bank_selection(result, bank)


def _extract_icici(data, password=''):
    raw, transactions, warnings = [], [], []
    opening = previous = None
    declared_totals = None
    metadata = {'bank': 'ICICI Bank', 'account': '', 'holder': '', 'pages': 0}
    try:
        document = pdfplumber.open(io.BytesIO(data), password=password or None)
    except Exception as exc:
        raise ValueError('Cannot open this PDF. Check the file and its password.') from exc
    with document:
        if len(document.pages) > 200:
            raise ValueError('Please upload a statement with 200 pages or fewer.')
        metadata['pages'] = len(document.pages)
        first_text = document.pages[0].extract_text() or ''
        if 'ICIC' not in first_text.upper():
            raise ValueError('This version supports the ICICI table layout in the supplied statement. Other bank layouts need a separate extraction adapter.')
        match = re.search(r'account number:\s*(\d+)', first_text, re.I)
        metadata['account'] = match[1] if match else ''
        match = re.search(r'^(M/S\..+)$', first_text, re.M)
        metadata['holder'] = match[1] if match else ''
        for page_no, page in enumerate(document.pages, 1):
            table_seen = False
            for table in page.extract_tables():
                if not table or len(table[0]) != 8 or clean(table[0][0]) != 'Date' or clean(table[0][1]) != 'Particulars':
                    continue
                table_seen = True
                for cells in table[1:]:
                    cells = [clean(cell) for cell in cells]
                    date, description, cheque, withdrawal, deposit, autosweep, reverse, closing = cells
                    if date.startswith('Page Total'):
                        declared_totals = (money(withdrawal or '0'), money(deposit or '0'))
                        continue
                    if not DATE.fullmatch(date):
                        if any(cells):
                            raise ValueError(f'Unrecognized table row on page {page_no}; conversion stopped to avoid omitting a transaction.')
                        continue
                    date = datetime.strptime(date.replace('-', '/'), '%d/%m/%Y').strftime('%d/%m/%Y')
                    absolute, signed = balance(closing)
                    if description.upper() in ('B/F', 'BROUGHT FORWARD', 'OPENING BALANCE'):
                        if opening is None:
                            opening = previous = signed
                        continue
                    if autosweep or reverse:
                        raise ValueError(f'Sweep transaction on page {page_no} needs a dedicated mapping before export.')
                    debit, credit = money(withdrawal or '0'), money(deposit or '0')
                    if (debit > 0) == (credit > 0) or min(debit, credit) < 0:
                        raise ValueError(f'Expected one positive withdrawal or deposit on page {page_no}, {date}.')
                    if previous is not None and previous - debit + credit != signed:
                        warnings.append({'row': len(transactions) + 1, 'message': f'Balance does not reconcile on page {page_no}, {date}.'})
                    previous = signed
                    record = dict(zip(RAW_FIELDS, [date, description, cheque, withdrawal, deposit, autosweep, reverse, closing, str(page_no), '1' if signed < 0 else '0']))
                    raw.append(record)
                    transactions.append({'date': date, 'description': description, 'voucher_type': 'Payment' if debit else 'Receipt', 'amount': str(debit or credit), 'closing': str(absolute), 'balance_side': 'Dr' if signed < 0 else 'Cr', 'page': page_no, 'cheque': cheque, 'ledger': ''})
            if not table_seen:
                warnings.append({'row': None, 'message': f'No recognized transaction table on page {page_no}. Review this page before exporting.'})
            page.close()
    if not transactions:
        raise ValueError('No transactions found. Use a text-based ICICI PDF with the same table layout as the supplied example. Scanned PDFs require OCR, which is not included.')
    payments = sum((money(t['amount']) for t in transactions if t['voucher_type'] == 'Payment'), Decimal(0))
    receipts = sum((money(t['amount']) for t in transactions if t['voucher_type'] == 'Receipt'), Decimal(0))
    if declared_totals and declared_totals != (payments, receipts):
        warnings.append({'row': None, 'message': 'Extracted totals differ from the statement totals. Review the source before export.'})
    if opening is None:
        warnings.append({'row': None, 'message': 'Opening balance was not found; the first transaction could not be reconciled.'})
    metadata.update({'opening': str(opening) if opening is not None else None, 'closing': str(previous), 'payments': str(payments), 'receipts': str(receipts), 'count': len(transactions), 'totals_checked': declared_totals is not None})
    return {'metadata': metadata, 'transactions': transactions, 'raw': raw, 'warnings': warnings}


def csv_bytes(rows, fields):
    stream = io.StringIO(newline='')
    writer = csv.DictWriter(stream, fieldnames=fields, extrasaction='ignore', lineterminator='\n')
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue().encode('utf-8-sig')


def xml_text(value):
    value = str(value).strip()
    if any(ord(c) < 32 and c not in '\t\n\r' for c in value) or any(0xD800 <= ord(c) <= 0xDFFF or ord(c) in (0xFFFE, 0xFFFF) for c in value):
        raise ValueError('Text contains characters that XML cannot represent.')
    return value


def tally_xml(rows, bank_ledger='Bank Account', suspense_ledger='Suspense Account'):
    bank_ledger, suspense_ledger = xml_text(bank_ledger), xml_text(suspense_ledger)
    if not bank_ledger or not suspense_ledger or bank_ledger.casefold() == suspense_ledger.casefold():
        raise ValueError('Enter distinct bank and default counterparty ledger names.')
    if not rows or len(rows) > 20000:
        raise ValueError('Export requires between 1 and 20,000 transactions.')
    root = ET.Element('ENVELOPE')
    ET.SubElement(ET.SubElement(root, 'HEADER'), 'TALLYREQUEST').text = 'Import Data'
    imp = ET.SubElement(ET.SubElement(root, 'BODY'), 'IMPORTDATA')
    ET.SubElement(ET.SubElement(imp, 'REQUESTDESC'), 'REPORTNAME').text = 'Vouchers'
    request = ET.SubElement(imp, 'REQUESTDATA')
    for row in rows:
        kind = row['voucher_type']
        if kind not in ('Receipt', 'Payment'):
            raise ValueError('Voucher type must be Receipt or Payment.')
        amount = money(row['amount'])
        if amount <= 0:
            raise ValueError('Transaction amounts must be positive.')
        counterparty = xml_text(row.get('ledger') or suspense_ledger)
        if not counterparty or counterparty.casefold() == bank_ledger.casefold():
            raise ValueError('A counterparty ledger cannot be the bank ledger.')
        date = datetime.strptime(row['date'], '%d/%m/%Y').strftime('%Y%m%d')
        message = ET.SubElement(request, 'TALLYMESSAGE', {'xmlns:UDF': 'TallyUDF'})
        voucher = ET.SubElement(message, 'VOUCHER', {'VCHTYPE': kind, 'ACTION': 'Create', 'OBJVIEW': 'Accounting Voucher View'})
        for tag, value in [('DATE', date), ('EFFECTIVEDATE', date), ('VOUCHERTYPENAME', kind), ('NARRATION', xml_text(row['description'])), ('PARTYLEDGERNAME', bank_ledger if kind == 'Receipt' else counterparty), ('PERSISTEDVIEW', 'Accounting Voucher View')]:
            ET.SubElement(voucher, tag).text = value
        bank_amount = -amount if kind == 'Receipt' else amount
        entries = [(bank_ledger, bank_amount), (counterparty, -bank_amount)]
        # The supplied XML always places the debit entry first.
        for ledger, number in sorted(entries, key=lambda item: item[1]):
            entry = ET.SubElement(voucher, 'ALLLEDGERENTRIES.LIST')
            for tag, value in [('LEDGERNAME', ledger), ('ISDEEMEDPOSITIVE', 'Yes' if number < 0 else 'No'), ('ISPARTYLEDGER', 'No'), ('AMOUNT', f'{number:.2f}')]:
                ET.SubElement(entry, tag).text = value
    ET.indent(root, space='  ')
    return ET.tostring(root, encoding='utf-8', xml_declaration=True)
