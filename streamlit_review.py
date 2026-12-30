"""Review operations shared by the Streamlit interface and its tests."""
from copy import deepcopy
from decimal import Decimal

from converter import money, tally_xml
from ocr_parser import _draft_result, validate_ocr_rows

EDIT_FIELDS = ('date','description','voucher_type','amount','closing','balance_side','ledger')


def editor_rows(rows):
    return [dict(entry=i, date=r['date'], description=r['description'],
                 voucher_type=r['voucher_type'], amount=r['amount'], closing=r['closing'],
                 balance_side=r.get('balance_side','Cr'), ledger=r.get('ledger',''),
                 page=r.get('page',0), verified=bool(r.get('ocr_corrected')))
            for i,r in enumerate(rows,1)]


def save_edits(result, edits):
    updated = deepcopy(result)
    is_ocr = bool(result['metadata'].get('ocr'))
    seen = set()
    for edit in edits:
        index = int(edit['entry'])-1
        if index < 0 or index >= len(updated['transactions']) or index in seen:
            raise ValueError('Invalid or duplicate transaction identifier.')
        seen.add(index)
        row = updated['transactions'][index]
        for field in EDIT_FIELDS:
            value = edit.get(field, row.get(field,''))
            value = '' if value is None else str(value).strip()
            if not is_ocr and field not in ('description','ledger') and value != str(row[field]):
                raise ValueError('Financial fields in text-based extractions are read-only.')
            row[field] = value
        if not row['description']:
            raise ValueError(f'Entry {index+1}: narration is required.')
        if is_ocr:
            # Explicit per-row verification acknowledges uncertain OCR. Saving
            # unrelated narration must never clear a financial review flag.
            row['ocr_corrected'] = edit.get('verified') is True
    if is_ocr:
        original_notes = [w['message'] for w in result['warnings']
                          if not w['message'].startswith(('Entry ','OCR import:','Opening balance is not independently'))]
        original_notes = list(dict.fromkeys(original_notes))
        refreshed = _draft_result(updated['transactions'],updated['raw'],
                                  result['metadata']['bank'],result['metadata']['pages'],original_notes)
        refreshed['metadata']['bank_selection'] = result['metadata'].get('bank_selection','auto')
        for name in ('ocr_layout','experimental','extraction'):
            if name in result['metadata']:refreshed['metadata'][name] = result['metadata'][name]
        return refreshed
    return updated


def sort_by_date(result):
    from datetime import datetime
    updated = deepcopy(result)
    updated['transactions'].sort(key=lambda r:datetime.strptime(r['date'],'%d/%m/%Y'))
    # Raw CSV remains the original OCR reading and source ordering.
    return save_edits(updated, [])


def export_ready(result, bank_ledger, counterparty_ledger, reviewed=False):
    rows = result['transactions']
    if not rows:
        raise ValueError('There are no transactions to export.')
    if result['metadata'].get('ocr'):
        errors = validate_ocr_rows(rows)
        if errors:
            raise ValueError('Correct the OCR validation issues before exporting. '+errors[0])
        if not reviewed:
            raise ValueError('Compare every OCR entry, the first balance, and the row count with the PDF, then confirm the review checkbox.')
    return tally_xml(rows,bank_ledger,counterparty_ledger)


def totals(rows):
    def total(kind):
        try:
            return sum((money(r['amount']) for r in rows if r['voucher_type']==kind),Decimal('0.00'))
        except ValueError:
            return None
    return total('Receipt'),total('Payment')


def balance_checks(result):
    """Check source order without inventing an opening balance for OCR."""
    previous = result['metadata'].get('opening')
    try:
        previous = None if previous in (None, '') else money(previous)
    except ValueError:
        previous = None
    checks = []
    for row in result['transactions']:
        try:
            amount, closing = money(row['amount']), money(row['closing'])
            if row['voucher_type'] not in ('Receipt', 'Payment') or row.get('balance_side','Cr') not in ('Cr','Dr') or amount <= 0 or closing < 0:
                raise ValueError('Invalid financial field')
            closing *= -1 if row.get('balance_side') == 'Dr' else 1
            delta = amount if row['voucher_type'] == 'Receipt' else -amount
            status = 'Opening not checked' if previous is None else ('Matches' if previous + delta == closing else 'Balance mismatch')
            previous = closing
            if row.get('ocr_financial_issue') and not row.get('ocr_corrected'):
                status = 'Review financial fields'
        except (ValueError, KeyError, TypeError):
            status, previous = 'Invalid financial fields', None
        checks.append(status)
    return checks


def apply_ledger(result, entries, ledger, overwrite=False):
    """Apply an exact ledger to an explicit set of matching transaction IDs."""
    ledger = ledger.strip()
    if not ledger:
        raise ValueError('Enter a counterparty ledger name.')
    identifiers = set(entries)
    edits = [dict(row, ledger=ledger) for row in editor_rows(result['transactions'])
             if row['entry'] in identifiers and (overwrite or not row['ledger'])]
    if not edits:
        raise ValueError('No matching entries need a ledger. Enable replacement to change existing mappings.')
    return save_edits(result, edits), len(edits)
