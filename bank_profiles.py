"""Bank choices and explicit extraction capabilities shown in the website."""
BANK_PROFILES = {
    'icici': {'name': 'ICICI Bank', 'text': True, 'ocr': True},
    'indusind': {'name': 'IndusInd Bank', 'text': True, 'ocr': True},
    'central': {'name': 'Central Bank of India', 'text': True, 'ocr': True},
    'baroda': {'name': 'Bank of Baroda', 'text': True, 'ocr': True},
    'canara': {'name': 'Canara Bank', 'text': True, 'ocr': True},
    'union': {'name': 'Union Bank of India', 'text': True, 'ocr': True},
    'pnb': {'name': 'Punjab National Bank', 'text': True, 'ocr': True},
    'boi': {'name': 'Bank of India', 'text': True, 'ocr': True},
    'hdfc': {'name': 'HDFC Bank', 'text': False, 'ocr': True},
    'sbi': {'name': 'State Bank of India', 'text': False, 'ocr': True},
    'axis': {'name': 'Axis Bank', 'text': False, 'ocr': True},
    'kotak': {'name': 'Kotak Mahindra Bank', 'text': False, 'ocr': True},
}


def apply_bank_selection(result, selected='auto'):
    if selected not in ('auto', 'general') and selected not in BANK_PROFILES:
        raise ValueError('Choose a supported bank or General (Experimental).')
    result['metadata']['bank_selection'] = selected
    if selected == 'general':
        result['metadata']['experimental'] = True
        result['metadata']['extraction'] = 'General (Experimental) — automatic OCR review' if result['metadata'].get('ocr') else 'General (Experimental) — automatic column detection'
        result['warnings'].insert(0, {'row': None, 'message': 'General (Experimental): this layout is not verified. Check every transaction, the row count, and totals against the source before exporting.'})
    elif selected in BANK_PROFILES:
        expected = BANK_PROFILES[selected]['name']
        detected = result['metadata']['bank']
        if detected not in ('Bank statement', expected):
            raise ValueError(f'The statement identifies {detected}, but {expected} was selected. Choose the matching bank or Auto-detect.')
        result['metadata']['bank'] = expected
    return result
