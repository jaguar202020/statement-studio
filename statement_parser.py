"""Header-driven adapters for ruled and aligned text bank statements.

Bank names are informational. A recognized name never substitutes for a valid
transaction schema or running-balance checks.
"""
import io
import re
import unicodedata
from difflib import SequenceMatcher
from itertools import permutations
from datetime import datetime
from decimal import Decimal

import pdfplumber

from converter import clean, money, RAW_FIELDS


def key(text):
    normalized = unicodedata.normalize('NFKC', clean(text)).casefold()
    return re.sub(r'[^a-z0-9]', '', normalized)


ALIASES = {
    'date': {'date', 'txndate', 'trandate', 'transdate', 'transactiondate', 'postingdate', 'postdate'},
    'value_date': {'valuedate', 'valdate'},
    'description': {'particulars', 'narration', 'description', 'accountdescription', 'transactiondescription', 'transactiondetails', 'transactionparticulars', 'details', 'remarks', 'transactionremarks'},
    'cheque': {'chqno', 'chequeno', 'chequenumber', 'chqrefno', 'chqnorefno', 'chqrefnumber', 'chqrefnum', 'chequereferenceno', 'chequerefno', 'refchequeno', 'refnochequeno', 'chqnoandrefno', 'instrno', 'instrumentid', 'instrumentno'},
    'reference': {'referenceno', 'referencenumber', 'refno', 'refnumber', 'transactionreference', 'transactionreferenceno', 'transactionid'},
    'debit': {'withdrawal', 'withdrawals', 'withdrawalamount', 'withdrawalamt', 'debit', 'debits', 'debitamount', 'debitamt', 'dramount', 'dramt', 'paidout'},
    'credit': {'deposit', 'deposits', 'depositamount', 'depositamt', 'credit', 'credits', 'creditamount', 'creditamt', 'cramount', 'cramt', 'paidin'},
    'amount': {'amount', 'transactionamount', 'txnamount', 'amountinr'},
    'direction': {'drcr', 'crdr', 'debitcredit', 'creditdebit', 'dc', 'type', 'transactiontype'},
    'balance': {'balance', 'balanceinr', 'closingbalance', 'runningbalance', 'availablebalance', 'balanceamount', 'bal', 'balanceamt'},
    'sweep': {'autosweep','sweep','sweepamount'},
    'reverse_sweep': {'reversesweep','reversesweepamount'},
}


def role(text):
    token = key(text)
    # Currency/unit suffixes occur on a second line in many headers.
    tokens = [token, re.sub(r'(?:inr|rs|rupees|amt|drcr|crdr|dr|cr)$', '', token)]
    for name, aliases in ALIASES.items():
        if any(t in aliases for t in tokens):
            return name
    # Only header-like text is eligible for flexible matching. Never classify
    # dates, account numbers or arbitrary narration by a substring match.
    normalized = unicodedata.normalize('NFKC', clean(text)).casefold()
    if re.search(r'\d', normalized) or len(normalized) > 90:
        return None
    words = re.findall(r'[a-z]+', normalized)
    if ''.join(words) == 'moneyin':
        return 'credit'
    words = [w for w in words if w not in {'inr','rs','rupee','rupees','currency','in','the','of','dd','mm','yyyy','yy'}]
    compact = ''.join(words)
    core_words = set(words) - {'amount','amt','transaction','txn','trn'}
    debit_words = {'debit','debits','debited','withdrawal','withdrawals','withdrawn','dr'}
    credit_words = {'credit','credits','credited','deposit','deposits','deposited','cr'}
    if core_words and core_words <= debit_words:
        return 'debit'
    if core_words and core_words <= credit_words:
        return 'credit'
    description_words = {'particulars','narration','description','details','remarks','information','memo'}
    if set(words) & description_words and set(words) <= description_words | {'transaction','txn','account','entry'}:
        return 'description'
    if set(words) & {'balance','bal'} and set(words) <= {'closing','running','available','ledger','account','balance','bal','amount','amt'}:
        return 'balance'
    stripped = compact
    for modifier in ('amount','amt','transaction','txn','trn'):
        stripped = stripped.replace(modifier,'')
    if compact in {'moneyin','paidintoaccount','amountreceived','receipts','creditsreceived'}:
        return 'credit'
    if compact in {'moneyout','paidfromaccount','amountpaid','payments','debitspaid'}:
        return 'debit'
    if stripped in {'debit','debits','debited','withdrawal','withdrawals','withdrawn','dr'}:
        return 'debit'
    if stripped in {'credit','credits','credited','deposit','deposits','deposited','cr'}:
        return 'credit'
    if compact in {'entrydate','bookingdate','bookdate','effectivedate','processeddate','dateposted','dateoftransaction','dateofposting','txndt','trandt','trndt','postdt','entrydt','datetime','dateandtime','transactiondatetime','postingdatetime','txndatetime'}:
        return 'date'
    if compact in {'valuedt','valdt','valuedate'}:
        return 'value_date'
    if compact in {'entrydetails','entrydescription','transactionnarration','transactionremarksdetails','particularsdescription','descriptionparticulars','narrationdetails','narrationparticulars','transactionmemo','memo','transactioninformation'}:
        return 'description'
    if compact in {'runningbal','closingbal','accountbalance','balanceaftertransaction','balanceaftertxn','ledgerbalance','balancerunning'}:
        return 'balance'
    if compact in {'drcrindicator','drcrflag','debitcreditindicator','debitcredittype','transactionindicator'}:
        return 'direction'
    if compact in {'transactionvalue','txnvalue','debitcreditamount','drcramount'}:
        return 'amount'
    # Modifiers may appear in either order, e.g. "Amount (INR) - Debit".
    candidates = [compact, stripped]
    for candidate in candidates:
        matches = {name for name,aliases in ALIASES.items() if candidate in aliases}
        if len(matches) == 1:
            return matches.pop()
    # Small spelling mistakes are accepted only with a clear winning role.
    # Short labels (Dr/Cr, date, bal) are never fuzzily interpreted.
    if len(compact) >= 6:
        scores = sorted(((max(SequenceMatcher(None,compact,alias).ratio() for alias in aliases),name)
                         for name,aliases in ALIASES.items()),reverse=True)
        if scores[0][0] >= .90 and scores[0][0] - scores[1][0] >= .08:
            return scores[0][1]
    return None


def schema(headers):
    mapping = {}
    for index, header in enumerate(headers):
        name = role(header)
        if name:
            if name in mapping:
                return None
            mapping[name] = index
    if 'date' not in mapping and 'value_date' in mapping:
        mapping['date'] = mapping['value_date']
    if not {'date', 'description', 'balance'} <= mapping.keys():
        return None
    if not ({'debit', 'credit'} <= mapping.keys() or 'amount' in mapping):
        return None
    return mapping


def parse_date(text):
    text = clean(text)
    # Day-first input is intentional; do not silently interpret US mm/dd dates.
    text = re.sub(r'(?<=\d)[.](?=\d)', '/', text)
    for pattern in ('%d/%m/%Y', '%d-%m-%Y', '%d/%m/%y', '%d-%m-%y', '%d %b %Y', '%d %b %y', '%d%b%Y', '%d-%b-%Y', '%d-%b-%y', '%d/%b/%Y', '%d %B %Y', '%Y-%m-%d', '%Y/%m/%d'):
        try:
            return datetime.strptime(text, pattern).strftime('%d/%m/%Y')
        except ValueError:
            pass
    raise ValueError(f'Unrecognized transaction date: {text!r}. Expected a day-first date or ISO date.')


def numeric(text, blank=False):
    text = clean(text)
    if text in ('', '-', '--', '—'):
        if blank:
            return Decimal('0.00'), None
        raise ValueError('A transaction balance is missing.')
    direction = None
    text = re.sub(r'\((CR|DR)\)\s*$', r' \1', text, flags=re.I)
    suffix = re.search(r'\s*(CR|DR|C|D)\.?$', text, re.I)
    if suffix:
        direction = 'Dr' if suffix[1].upper() in ('DR', 'D') else 'Cr'
        text = text[:suffix.start()].strip()
    text = re.sub(r'^(?:INR|RS\.?)\s*', '', text, flags=re.I).replace('₹', '').strip()
    if text.startswith('(') and text.endswith(')'):
        text = '-' + text[1:-1]
    number = money(text.lstrip('+'))
    if direction == 'Dr':
        number = -abs(number)
    elif direction == 'Cr':
        if number < 0:
            raise ValueError('Conflicting negative amount and Cr indicator.')
        number = abs(number)
    return number, direction


def amounts(row):
    if 'debit' in row and 'credit' in row:
        debit, dr_side = numeric(row['debit'], blank=True)
        credit, cr_side = numeric(row['credit'], blank=True)
        if debit != 0 and dr_side == 'Cr' or credit != 0 and cr_side == 'Dr':
            raise ValueError('Amount direction conflicts with its debit/credit column.')
        debit = abs(debit) if dr_side == 'Dr' else debit
        if debit < 0 or credit < 0 or (debit > 0) == (credit > 0):
            raise ValueError('Expected exactly one positive debit or credit.')
        return debit, credit
    amount, side = numeric(row.get('amount', ''))
    flag = key(row.get('direction', ''))
    if flag:
        if flag not in ('dr', 'cr', 'd', 'c', 'debit', 'credit', 'withdrawal', 'deposit'):
            raise ValueError(f'Unknown debit/credit indicator: {row["direction"]!r}.')
        indicated = 'Dr' if flag in ('dr', 'd', 'debit', 'withdrawal') else 'Cr'
        if side and side != indicated:
            raise ValueError('Conflicting amount direction indicators.')
        if indicated == 'Cr' and amount < 0:
            raise ValueError('A negative credit amount is ambiguous.')
        side = indicated
    if not side and amount < 0:
        side = 'Dr'
    if not side:
        raise ValueError('A single amount column needs a Dr/Cr indicator. Positive unsigned amounts are ambiguous.')
    if amount == 0:
        raise ValueError('Zero-value transactions are not supported.')
    return (abs(amount), Decimal('0.00')) if side == 'Dr' else (Decimal('0.00'), abs(amount))


def table_rows(table):
    """Recognize one/two-line headers, including repeated page headers."""
    for start in range(min(6, len(table))):
        for height in (1, 2, 3):
            section = table[start:start + height]
            if len(section) != height or not section or len({len(r) for r in section}) != 1:
                continue
            headers = [' '.join(clean(r[i]) for r in section) for i in range(len(section[0]))]
            mapping = schema(headers)
            if mapping:
                end = start + height
                # Some generators print currency/date units in a separate row
                # even though the field names already form a complete header.
                units = {'','inr','ininr','rs','rupees','inrupees','ddmmyyyy','ddmmyy','yyyymmdd'}
                while end < len(table) and any(clean(c) for c in table[end]) and all(key(c) in units for c in table[end]):
                    end += 1
                return mapping, table[end:]
    return None, []


def infer_table_rows(table):
    """Infer unfamiliar ruled columns only when one complete balance model fits.

    At least three dated transactions and two exact balance links are required.
    Known headers constrain the search; ambiguous alternatives are rejected.
    This never invents a transaction value or repairs a malformed row.
    """
    if len(table) < 4 or len({len(r) for r in table}) != 1:
        return None, []
    width = len(table[0])
    if not 4 <= width <= 12:
        return None, []
    for start in range(min(6,len(table)-3)):
        headers = table[start]
        # A headerless continuation must keep its carried schema. Never treat
        # an actual transaction as a new header and silently discard that row.
        if any(re.search(r'\d',clean(cell)) for cell in headers) or sum(bool(re.search(r'[A-Za-z]',clean(cell))) for cell in headers) < 3:
            continue
        body = table[start+1:]
        known = {}
        for i,header in enumerate(headers):
            name = role(header)
            if name:
                known.setdefault(name,[]).append(i)
        date_candidates = known.get('date') or known.get('value_date') or range(width)
        solutions = []
        for date_index in date_candidates:
            dated = []
            for row in body:
                try:
                    parse_date(row[date_index])
                    dated.append(row)
                except (ValueError,TypeError):
                    pass
            if len(dated) < 3:
                continue
            descriptions = known.get('description',[])
            if not descriptions:
                descriptions = [i for i in range(width) if i != date_index
                                and all(re.search(r'[A-Za-z]',clean(r[i])) for r in dated)
                                and sum(len(clean(r[i])) for r in dated)/len(dated) >= 10]
            numbers = {}
            for i in range(width):
                if i == date_index or i in descriptions or i in known.get('cheque',[]) or i in known.get('reference',[]):
                    continue
                try:
                    numbers[i] = [numeric(r[i],blank=True) for r in dated]
                except (ValueError,TypeError):
                    pass
            if len(numbers) > 6:
                continue
            for description_index in descriptions:
                for balance_index,debit_index,credit_index in permutations(numbers,3):
                    mapping = {'date':date_index,'description':description_index,'balance':balance_index,
                               'debit':debit_index,'credit':credit_index}
                    if any(name in known and known[name] != [index] for name,index in mapping.items()):
                        continue
                    if 'amount' in known or 'direction' in known:
                        continue
                    movements,balances = [],[]
                    for n,row in enumerate(dated):
                        debit,ds = numbers[debit_index][n]
                        credit,cs = numbers[credit_index][n]
                        closing = numbers[balance_index][n][0]
                        debit = abs(debit) if ds == 'Dr' else debit
                        if not clean(row[balance_index]) or ds == 'Cr' and debit != 0 or cs == 'Dr' and credit != 0 or debit < 0 or credit < 0 or (debit > 0) == (credit > 0):
                            break
                        movements.append(credit-debit)
                        balances.append(closing)
                    else:
                        forward = all(balances[i-1]+movements[i] == balances[i] for i in range(1,len(dated)))
                        reverse = all(balances[i]+movements[i-1] == balances[i-1] for i in range(1,len(dated)))
                        if forward or reverse:
                            for name in ('cheque','reference','value_date'):
                                if len(known.get(name,[])) == 1:
                                    mapping[name] = known[name][0]
                            solutions.append(mapping)
                # Single amount layouts still need a printed direction (a
                # Dr/Cr column, suffix, or explicit negative debit). Never
                # derive unsigned transaction directions from balances alone.
                if 'debit' not in known and 'credit' not in known:
                    flags = {'dr','cr','d','c','debit','credit','withdrawal','deposit'}
                    direction_columns = known.get('direction') or [i for i in range(width)
                        if i not in numbers and i not in (date_index,description_index)
                        and all(key(row[i]) in flags for row in dated)]
                    for balance_index,amount_index in permutations(numbers,2):
                        for direction_index in list(direction_columns) or [None]:
                            mapping = {'date':date_index,'description':description_index,'balance':balance_index,'amount':amount_index}
                            if direction_index is not None:
                                mapping['direction'] = direction_index
                            if any(name in known and known[name] != [index] for name,index in mapping.items()) or 'direction' in known and direction_index is None:
                                continue
                            movements,balances = [],[]
                            try:
                                for n,row in enumerate(dated):
                                    if not clean(row[balance_index]):
                                        raise ValueError('Missing balance')
                                    debit,credit = amounts({'amount':row[amount_index], 'direction':row[direction_index] if direction_index is not None else ''})
                                    movements.append(credit-debit)
                                    balances.append(numbers[balance_index][n][0])
                            except ValueError:
                                continue
                            forward = all(balances[i-1]+movements[i] == balances[i] for i in range(1,len(dated)))
                            reverse = all(balances[i]+movements[i-1] == balances[i-1] for i in range(1,len(dated)))
                            if forward or reverse:
                                for name in ('cheque','reference','value_date'):
                                    if len(known.get(name,[])) == 1:
                                        mapping[name] = known[name][0]
                                solutions.append(mapping)
            if len(solutions) > 1:
                break
        if len(solutions) > 1:
            raise ValueError('Several column interpretations fit this PDF. Automatic detection stopped because the layout is ambiguous; a column mapping or a clearer bank export is needed.')
        if solutions:
            return solutions[0],body
    return None, []


def word_lines(page):
    groups = []
    for word in sorted(page.extract_words(x_tolerance=2, y_tolerance=3), key=lambda w: (w['top'], w['x0'])):
        if not groups or abs(word['top'] - groups[-1][0]['top']) > 3:
            groups.append([word])
        else:
            groups[-1].append(word)
    return [sorted(line, key=lambda w: w['x0']) for line in groups]


def column_mapping(columns):
    mapping = {}
    for index,(name,_,_) in enumerate(columns):
        if name is None:
            continue
        if name in mapping:
            return None
        mapping[name] = index
    if 'date' not in mapping and 'value_date' in mapping:
        mapping['date'] = mapping['value_date']
    if {'date','description','balance'} <= mapping.keys() and ({'debit','credit'} <= mapping.keys() or 'amount' in mapping):
        return mapping
    return None


def header_spans(lines,gap=16):
    """Join vertically stacked header words without absorbing dated data rows."""
    if not lines or any(re.search(r'\d',w['text']) for line in lines for w in line):
        return []
    spans = []
    for word in lines[0]:
        if not spans or word['x0'] - spans[-1][-1]['x1'] > gap:
            spans.append([word])
        else:
            spans[-1].append(word)
    if len(spans) < 3:
        return []
    # Use the first line's physical column gaps for all continuation lines.
    edges = [(left[-1]['x1'] + right[0]['x0']) / 2 for left,right in zip(spans,spans[1:])]
    for line in lines[1:]:
        for word in line:
            center = (word['x0']+word['x1'])/2
            index = sum(center >= edge for edge in edges)
            spans[index].append(word)
    return [(role(' '.join(w['text'] for w in words)),min(w['x0'] for w in words),max(w['x1'] for w in words)) for words in spans]


def aligned_layout(page,header_gap=16):
    """Locate reusable header geometry for PDF text and OCR word boxes."""
    lines = word_lines(page)
    for line_index, line in enumerate(lines):
        stacked = None
        for height in (3,2,1):
            section = lines[line_index:line_index+height]
            if len(section) != height:
                continue
            possible = header_spans(section,gap=header_gap)
            if column_mapping(possible):
                stacked = possible,height
                break
        columns, index = [], 0
        while index < len(line):
            found = None
            for width in range(min(4, len(line) - index), 0, -1):
                words = line[index:index + width]
                # Never join words across a large gap between different columns.
                if any(b['x0'] - a['x1'] > header_gap for a, b in zip(words, words[1:])):
                    continue
                name = role(' '.join(w['text'] for w in words))
                if name:
                    found = (name, words[0]['x0'], words[-1]['x1'], width)
                    break
            if found:
                columns.append(found[:3]); index += found[3]
            else:
                index += 1
        header_height = 1
        if stacked:
            columns,header_height = stacked
        mapping = column_mapping(columns)
        if mapping is None:
            continue
        boundaries = [page.bbox[0]] + [max((columns[i-1][2] + columns[i][1]) / 2, columns[i][1] - 20) if columns[i-1][0] not in ('description', 'cheque', 'reference') else columns[i][1] - 20 for i in range(1, len(columns))] + [page.bbox[2] + 1]
        return {'mapping':mapping,'columns':columns,'boundaries':boundaries,
                'lines':lines[line_index+header_height:],
                'header_bottom':max(w['bottom'] for part in lines[line_index:line_index+header_height] for w in part)}
    return None


def aligned_rows(page):
    """Fallback for unruled PDFs whose headers and values align in columns."""
    layout = aligned_layout(page)
    if layout is not None:
        mapping,columns,boundaries = layout['mapping'],layout['columns'],layout['boundaries']
        rows = []
        for words in layout['lines']:
            text = clean(' '.join(w['text'] for w in words))
            if re.match(r'^(?:page\s+\d|note\s*:|legends|this is|please |sincerely|generated on|end of statement)', text, re.I):
                continue
            values = [''] * len(columns)
            for w in words:
                midpoint = (w['x0'] + w['x1']) / 2
                for i in range(len(columns)):
                    if boundaries[i] <= midpoint < boundaries[i+1]:
                        values[i] += ' ' + w['text']
                        break
            rows.append([clean(v) for v in values])
        return mapping, rows
    return None, []


def recover_collapsed_table(page, table, mapping, rows):
    """Recover aligned columns only when PDF borders merged all body cells.

    Require an exact, ordered match of date anchors before accepting recovery.
    Invalid values still pass through the normal strict transaction validator.
    """
    date_index = mapping['date']
    populated = [r for r in rows if any(clean(c) for c in r)]
    if not populated or not all(clean(r[date_index]) and all(not clean(c) for i,c in enumerate(r) if i != date_index) for r in populated):
        return None
    anchor = re.compile(r'^\s*(\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}[-/]\d{1,2}[-/]\d{2,4})(?=\s|$)', re.M)
    source_dates = [parse_date(m[1]) for r in populated for m in anchor.finditer(r[date_index])]
    if not source_dates:
        return None
    recovered_mapping, recovered_rows = aligned_rows(page.crop(table.bbox))
    if recovered_mapping is None:
        raise ValueError('Merged PDF table detected, but its aligned columns could not be recovered. No transactions were omitted or guessed.')
    recovered_dates = [parse_date(r[recovered_mapping['date']]) for r in recovered_rows if clean(r[recovered_mapping['date']])]
    if recovered_dates != source_dates:
        raise ValueError('Merged PDF table recovery did not preserve every dated row. Conversion stopped for layout review.')
    return recovered_mapping, recovered_rows


def baroda_columns(page):
    """Locate the exact seven-column header, independent of absolute page size."""
    expected = ['date', 'value_date', 'description', 'cheque', 'debit', 'credit', 'balance']
    for line in word_lines(page):
        columns, index = [], 0
        while index < len(line):
            for width in range(min(3, len(line)-index), 0, -1):
                words = line[index:index+width]
                name = role(' '.join(w['text'] for w in words))
                if name:
                    columns.append((name, words[0]['x0'], max(w['bottom'] for w in words)))
                    index += width
                    break
            else:
                index += 1
        if [c[0] for c in columns] == expected:
            return {'width': page.width, 'names': expected, 'edges': [0] + [c[1]-5 for c in columns[1:]] + [page.width], 'header_bottom': columns[0][2]}
    return None


def baroda_rows(page, columns, has_header=False):
    """Use horizontal table bands to retain vertically centered amounts."""
    if abs(page.width-columns['width']) > 1:
        raise ValueError('Bank of Baroda page width changed; transaction columns need review.')
    values = []
    mapping = {name: i for i, name in enumerate(columns['names'])}
    for table in page.find_tables():
        if not table.rows or not all(len(row.cells) == 1 for row in table.rows):
            continue
        for band in table.rows:
            x0, top, x1, bottom = band.bbox
            if has_header and top < columns['header_bottom']:
                continue
            row = []
            for left, right in zip(columns['edges'], columns['edges'][1:]):
                box = (max(left, x0), top, min(right, x1), bottom)
                row.append(clean(page.crop(box).extract_text(x_tolerance=2, y_tolerance=3)))
            if not any(row):
                continue
            # Every data band must carry both dates. Never export a partial page.
            try:
                parse_date(row[0]); parse_date(row[1])
            except ValueError as exc:
                raise ValueError('Unrecognized Bank of Baroda transaction band; conversion stopped to avoid omitted entries.') from exc
            values.append(row)
    if not values:
        raise ValueError('No Bank of Baroda transaction bands found on this page.')
    return mapping, values


BANKS = [('ICICI Bank', r'\bICICI\b'), ('HDFC Bank', r'\bHDFC\b'), ('State Bank of India', r'\bSTATE BANK OF INDIA\b|\bSBI\b'), ('Axis Bank', r'\bAXIS BANK\b'), ('Kotak Mahindra Bank', r'\bKOTAK\b'), ('Punjab National Bank', r'\bPUNJAB NATIONAL BANK\b'), ('Central Bank of India', r'\bCENTRAL BANK OF INDIA\b'), ('Bank of Baroda', r'\bBANK OF BARODA\b'), ('Canara Bank', r'\bCANARA BANK\b'), ('Union Bank of India', r'\bUNION BANK\b'), ('IDFC FIRST Bank', r'\bIDFC\b'), ('YES Bank', r'\bYES BANK\b'), ('IndusInd Bank', r'\bINDUSIND\b'), ('Federal Bank', r'\bFEDERAL BANK\b'), ('Bank of India', r'\bBANK OF INDIA\b')]

IFSC_BANKS = {'ICIC': 'ICICI Bank', 'HDFC': 'HDFC Bank', 'SBIN': 'State Bank of India', 'UTIB': 'Axis Bank', 'KKBK': 'Kotak Mahindra Bank', 'PUNB': 'Punjab National Bank', 'CBIN': 'Central Bank of India', 'BARB': 'Bank of Baroda', 'CNRB': 'Canara Bank', 'UBIN': 'Union Bank of India', 'BKID': 'Bank of India', 'INDB': 'IndusInd Bank'}


def extract_generic(data, password=''):
    records, warnings, openings = [], [], []
    metadata = {'bank': 'Bank statement', 'account': '', 'holder': '', 'extraction': 'Automatic column detection', 'totals_checked': False}
    with pdfplumber.open(io.BytesIO(data), password=password or None) as document:
        metadata['pages'] = len(document.pages)
        first_text = document.pages[0].extract_text() or ''
        # Examine only the heading to avoid identifying a payee's bank as the issuer.
        heading = '\n'.join(first_text.splitlines()[:8])
        metadata['bank'] = next((name for name, pattern in BANKS if re.search(pattern, heading, re.I)), 'Bank statement')
        ifsc = re.search(r'\b(?:IFSC(?:\s+Code)?|IFS\s+Code)\s*[:\-]?\s*([A-Z]{4}0[A-Z0-9]{6})\b', first_text, re.I)
        if ifsc and ifsc[1][:4].upper() in IFSC_BANKS:
            metadata['bank'] = IFSC_BANKS[ifsc[1][:4].upper()]
        if re.search(r'IFSC\s*(?:Code)?\s*:\s*BARB\w+', first_text, re.I):
            metadata['bank'] = 'Bank of Baroda'
        baroda_layout = baroda_columns(document.pages[0]) if metadata['bank'] == 'Bank of Baroda' else None
        if baroda_layout and not any(
            table.rows and all(len(row.cells) == 1 for row in table.rows)
            for table in document.pages[0].find_tables()
        ):
            baroda_layout = None
        if baroda_layout:
            metadata['extraction'] = 'Bank of Baroda row-band adapter'
        account = re.search(r'(?:account\s*(?:number|no\.?)|statement\s+of\s+account|a/c\s*(?:no\.?)?)\s*[:\-]?\s*([Xx*\d]{4,})', first_text, re.I)
        holder = re.search(r'(?:account\s*(?:holder(?:\s+name)?|name)|customer\s*name)[ \t]*:[ \t]*([^\r\n]+)', first_text, re.I)
        metadata['account'] = account[1] if account else ''
        metadata['holder'] = clean(re.split(r'\s+Address\s*:', holder[1], maxsplit=1, flags=re.I)[0]) if holder else ''
        period = re.search(r'(?:statement\s+period|transaction\s+date\s+from|for\s+period)\s*:?\s*(\d{2}[-/]\d{2}[-/]\d{4})\s*to\s*:?\s*(\d{2}[-/]\d{2}[-/]\d{4})', first_text, re.I)
        if period:
            metadata['declared_period'] = [parse_date(period[1]), parse_date(period[2])]
        carried_table = None
        for page_no, page in enumerate(document.pages, 1):
            sources = []
            if baroda_layout:
                current_layout = baroda_columns(page)
                if current_layout:
                    baroda_layout = current_layout
                sources.append(baroda_rows(page, baroda_layout, has_header=current_layout is not None))
            for table_object in ([] if sources else page.find_tables()):
                table = table_object.extract()
                mapping, rows = table_rows(table)
                if mapping is None:
                    mapping,rows = infer_table_rows(table)
                    if mapping:
                        metadata['inferred_layout'] = True
                        metadata['extraction'] = 'Automatic columns (verified by running balances)'
                if mapping:
                    recovered = recover_collapsed_table(page, table_object, mapping, rows)
                    if recovered:
                        mapping, rows = recovered
                        carried_table = None
                        metadata['extraction'] = 'Aligned columns (recovered merged PDF table)'
                    else:
                        carried_table = (dict(mapping), len(table[0]))
                    sources.append((mapping, rows))
                elif carried_table and table:
                    previous_mapping, width = carried_table
                    # Headerless continuation tables must retain the column count
                    # and begin with a real date in the cached date column.
                    if all(len(row) == width for row in table):
                        dated = next((row for row in table if clean(row[previous_mapping['date']])), None)
                        if dated is not None:
                            try:
                                parse_date(clean(dated[previous_mapping['date']]))
                            except ValueError:
                                continue
                            sources.append((dict(previous_mapping), table))
            if not sources:
                mapping, rows = aligned_rows(page)
                if mapping:
                    sources.append((mapping, rows))
            if not sources:
                warnings.append({'row': None, 'message': f'No recognized transaction columns on page {page_no}. Review this page for missing entries.'})
            for mapping, rows in sources:
                for cells in rows:
                    row = {name: clean(cells[i]) if i < len(cells) else '' for name, i in mapping.items()}
                    text = clean(' '.join(clean(c) for c in cells))
                    if not text:
                        continue
                    if role(row.get('date')) in ('date', 'value_date'):
                        continue
                    description = row.get('description', '')
                    marker = key(description)
                    if marker in ('bf', 'broughtforward', 'openingbalance', 'balancebroughtforward', 'openingbal'):
                        openings.append(numeric(row.get('balance', ''))[0])
                        continue
                    if re.match(r'^(?:grand\s+total|page\s+total|total\b|closing\s+balance|balance\s+carried\s+forward|c/f\b)', text, re.I) or marker in ('closingbalance', 'balancecarriedforward', 'cf'):
                        continue
                    # Only a narration/ref continuation may omit the date and amounts.
                    if not row.get('date'):
                        financial = any(row.get(k) not in (None, '', '-', '--', '—') for k in ('debit', 'credit', 'amount', 'balance', 'direction'))
                        if financial or not records:
                            raise ValueError(f'Undated or ambiguous row on page {page_no}; conversion stopped to avoid dropping data.')
                        if description:
                            records[-1]['description'] += ' ' + description
                        if row.get('cheque'):
                            records[-1]['cheque'] = clean(records[-1]['cheque'] + ' ' + row['cheque'])
                        if row.get('reference'):
                            records[-1]['reference'] = clean(records[-1]['reference'] + ' ' + row['reference'])
                        continue
                    try:
                        date = parse_date(row['date'])
                        reversal_deposit = False
                        nonposting = (metadata['bank'] == 'Central Bank of India' and 'value_date' in mapping
                                      and row.get('cheque','') not in ('', '-', '--', '—')
                                      and re.match(r'^(?:Funds insufficient\b|OUT-CHQ RETURN\b|otrthan Dat fild\b)', description, re.I)
                                      and numeric(row.get('debit', ''), blank=True)[0] == 0
                                      and numeric(row.get('credit', ''), blank=True)[0] == 0)
                        if nonposting:
                            debit, credit = Decimal('0.00'), Decimal('0.00')
                        elif metadata['bank'] == 'Canara Bank' and description.upper().startswith('UPI/REV/') and numeric(row.get('debit', ''), blank=True)[0] == 0 and numeric(row.get('credit', ''), blank=True)[0] < 0:
                            debit, credit = Decimal('0.00'), abs(numeric(row['credit'])[0])
                            reversal_deposit = True
                        else:
                            debit, credit = amounts(row)
                        source_balance = row.get('balance', '')
                        uncertain_balance = None
                        zero_placeholder = False
                        try:
                            signed, _ = numeric(source_balance)
                            # This CBI layout prints 0.0 for a missing running balance.
                            # Do not treat unsigned zero in other formats as missing.
                            if metadata['bank'] == 'Central Bank of India' and source_balance == '0.0' and 'value_date' in mapping:
                                signed = None
                                uncertain_balance = Decimal('0.00')
                                zero_placeholder = True
                        except ValueError:
                            # Some source PDFs print a slash instead of a sign.
                            # Defer this case; require agreement from BOTH neighbors.
                            if not re.fullmatch(r'/[\d,]+\.\d{2}', source_balance):
                                raise
                            uncertain_balance = money(source_balance[1:])
                            signed = None
                        if not description:
                            raise ValueError('Transaction narration is missing.')
                    except ValueError as exc:
                        raise ValueError(f'Page {page_no}: {exc}') from exc
                    records.append({'date': date, 'description': description, 'cheque': row.get('cheque', ''), 'reference': row.get('reference', ''), 'debit': debit, 'credit': credit, 'signed': signed, 'source_balance': source_balance, 'uncertain_balance': uncertain_balance, 'zero_placeholder': zero_placeholder, 'page': page_no, 'reversal_deposit': reversal_deposit, 'source_credit': row.get('credit', ''), 'source_debit': row.get('debit', ''), 'nonposting': bool(nonposting)})
            page.close()
    if not records:
        raise ValueError('No supported transaction layout found. Use a text-based PDF with Date, Narration/Particulars, Balance, and Debit/Credit columns (or Amount with Dr/Cr). For a scanned PDF, choose its supported bank under local OCR review mode.')
    dates = [datetime.strptime(r['date'], '%d/%m/%Y') for r in records]
    if metadata.get('declared_period'):
        period_start, period_end = [datetime.strptime(value, '%d/%m/%Y') for value in metadata['declared_period']]
        outside = sum(not period_start <= date <= period_end for date in dates)
        if outside:
            warnings.append({'row': None, 'message': f'{outside} source transaction(s) fall outside the statement header period {metadata["declared_period"][0]} to {metadata["declared_period"][1]}. Their printed dates and entries have been retained; review the source before import.'})
    ascending = all(a <= b for a, b in zip(dates, dates[1:]))
    descending = all(a >= b for a, b in zip(dates, dates[1:]))
    def breaks(items):
        return sum(a['signed'] - b['debit'] + b['credit'] != b['signed'] for a, b in zip(items, items[1:]) if a['signed'] is not None and b['signed'] is not None)
    if descending and (not ascending or breaks(list(reversed(records))) < breaks(records)):
        records.reverse()
        metadata['source_order'] = 'Newest first; exported oldest first'
    elif not ascending:
        forward_breaks, reverse_breaks = breaks(records), breaks(list(reversed(records)))
        if reverse_breaks == 0 and forward_breaks > 0:
            records.reverse()
        elif forward_breaks != 0 or reverse_breaks == 0:
            raise ValueError('Transaction dates are in mixed order and the running balances cannot establish an unambiguous posting sequence.')
        metadata['source_order'] = 'Bank posting sequence confirmed by running balances; printed dates contain exceptions'
        warnings.append({'row': None, 'message': 'Some printed transaction dates are out of order. Entries follow the bank posting sequence confirmed by running balances; their original dates have been preserved.'})
    for index, record in enumerate(records):
        if record.get('reversal_deposit'):
            before = records[index-1] if index > 0 else None
            after = records[index+1] if index+1 < len(records) else None
            if before is None or after is None or before['signed'] is None or after['signed'] is None or before['signed'] + record['credit'] != record['signed'] or record['signed'] - after['debit'] + after['credit'] != after['signed']:
                raise ValueError(f'Page {record["page"]}: negative reversal deposit cannot be confirmed from both neighboring balances.')
            warnings.append({'row': index+1, 'message': f'Page {record["page"]}, {record["date"]}: source reversal deposit {record["source_credit"]!r} was mapped to a Receipt of {record["credit"]:.2f}; both neighboring balances confirm the increase. The raw CSV preserves its printed negative sign.'})
        if record['uncertain_balance'] is None:
            continue
        before = records[index-1] if index > 0 else None
        after = records[index+1] if index+1 < len(records) else None
        if before is None or after is None or before['signed'] is None or after['signed'] is None:
            raise ValueError(f'Page {record["page"]}: ambiguous balance {record["source_balance"]!r} needs valid transactions on both sides.')
        forward = before['signed'] - record['debit'] + record['credit']
        backward = after['signed'] + after['debit'] - after['credit']
        if forward != backward or (not record['zero_placeholder'] and abs(forward) != record['uncertain_balance']):
            raise ValueError(f'Page {record["page"]}: ambiguous balance {record["source_balance"]!r} cannot be reconciled from both neighboring transactions.')
        record['signed'] = forward
        warning_row = None if record['nonposting'] else 1 + sum(not r['nonposting'] for r in records[:index])
        warnings.append({'row': warning_row, 'message': f'Page {record["page"]}, {record["date"]}: source balance {record["source_balance"]!r} was interpreted as {forward:.2f}; both neighboring balances confirm this value. The raw CSV preserves the printed balance. Review this source anomaly before import.'})
    for index, record in enumerate(records):
        if not record['nonposting']:
            continue
        before = records[index-1] if index > 0 else None
        after = records[index+1] if index+1 < len(records) else None
        if before is None or after is None or before['signed'] != record['signed'] or record['signed'] - after['debit'] + after['credit'] != after['signed']:
            raise ValueError(f'Page {record["page"]}: cheque-return notice has no posted amount but its unchanged balance cannot be confirmed from both neighboring entries.')
        warnings.append({'row': None, 'message': f'Page {record["page"]}, {record["date"]}: cheque-return notice with no posted amount retained in raw CSV only; neighboring balances confirm no movement. No Tally voucher was created for this notice.'})
    if len(set(openings)) > 1:
        raise ValueError('Conflicting opening balances were found. Review the statement layout.')
    opening = openings[0] if openings else None
    previous = opening
    if opening is None:
        warnings.append({'row': None, 'message': 'Opening balance not detected. The first transaction could not be reconciled.'})
    raw, transactions = [], []
    for r in records:
        signed, debit, credit = r['signed'], r['debit'], r['credit']
        if previous is not None and previous - debit + credit != signed:
            warnings.append({'row': len(transactions) + 1, 'message': f'Balance does not reconcile on page {r["page"]}, {r["date"]}.'})
        previous = signed
        side = 'Dr' if signed < 0 else 'Cr'
        # Keep the existing raw CSV schema without losing a separate reference.
        cheque = '' if r['cheque'] in ('', '-', '--', '—') else r['cheque']
        reference = '' if r['reference'] in ('', '-', '--', '—') else r['reference']
        identifier = f'{cheque} / Ref: {reference}' if cheque and reference else cheque or reference
        raw_balance = r['source_balance'] if r['uncertain_balance'] is not None else f'{abs(signed):.2f} {side}'
        raw_credit = r['source_credit'] if r.get('reversal_deposit') else str(credit) if credit else ''
        raw.append(dict(zip(RAW_FIELDS, [r['date'], r['description'], identifier, str(debit) if debit else '', raw_credit, '', '', raw_balance, str(r['page']), '1' if signed < 0 else '0'])))
        if r['nonposting']:
            raw[-1].update({'Withdrawals': r['source_debit'], 'Deposits': r['source_credit'], 'Balance(INR)': r['source_balance']})
            continue
        transactions.append({'date': r['date'], 'description': r['description'], 'voucher_type': 'Payment' if debit else 'Receipt', 'amount': str(debit or credit), 'closing': str(abs(signed)), 'balance_side': side, 'page': r['page'], 'cheque': cheque, 'reference': reference, 'source_balance': r['source_balance'], 'ledger': ''})
    if metadata.get('inferred_layout'):
        warnings.append({'row': None, 'message': 'Unfamiliar headers: columns were inferred using a unique running-balance interpretation. Check the column meanings, first balance, dates, row count and totals against the PDF before export.'})
    warnings.append({'row': None, 'message': 'Automatic layout detection: verify the row count and totals against the PDF before importing into Tally.'})
    metadata.update({'opening': str(opening) if opening is not None else None, 'closing': str(previous), 'payments': str(sum((r['debit'] for r in records), Decimal('0.00'))), 'receipts': str(sum((r['credit'] for r in records), Decimal('0.00'))), 'count': len(transactions)})
    return {'metadata': metadata, 'transactions': transactions, 'raw': raw, 'warnings': warnings}
