"""OCR column maps for scans of the eight supplied text statement layouts."""
import re

LAYOUTS = {
    'icici': ([.0227,.0918,.3901,.4560,.5660,.6760,.7638,.8517,.9837], ['date','description','cheque','debit','credit','sweep','reverse_sweep','balance'], .382),
    'indusind': ([.043,.1436,.436,.5457,.6279,.7376,.8473,.957], ['date','description','reference','cheque','debit','credit','balance'], .474),
    'central': ([.0607,.1283,.1959,.2522,.3085,.6014,.7028,.8041,.9393], ['date','value_date','branch','cheque','description','debit','credit','balance'], .334),
    'baroda': ([.012,.097,.192,.442,.515,.683,.842,.976], ['date','value_date','description','cheque','debit','credit','balance'], .269),
    'canara': ([.025,.125,.58,.735,.875,.99], ['date','description','debit','credit','balance'], .341),
    'union': ([.0403,.1233,.2329,.7248,.8379,.9597], ['date','reference','description','amount','balance'], .439),
    'pnb': ([.0605,.1648,.2765,.3659,.4181,.567,.9395], ['date','cheque','amount','direction','balance','description'], .569),
    'boi': ([.0745,.1408,.2289,.5224,.6471,.7719,.9189], ['serial','date','description','debit','credit','balance'], .404),
}


def read_page(words, bank, page_no, rows, raw, warnings):
    """Read normalized OCR boxes; never replace uncertain financial text with zero."""
    from ocr_parser import _date, _number
    from converter import RAW_FIELDS
    from statement_parser import numeric
    edges, fields, first_header = LAYOUTS[bank]
    token = lambda w: re.sub('[^a-z]', '', w['text'].lower())
    # The older public Canara scan has a different eight-column table.
    if bank == 'canara' and any(token(w) in ('datetime', 'dateandtime') for w in words):
        return False
    date_col = fields.index('date')
    left, right = edges[date_col:date_col+2]
    header_words = [w for w in words if left <= w['x'] < right and token(w) in ('date','postdate','trandate','transactiondate')]
    header = max((w['y'] for w in header_words), default=first_header if page_no == 1 else 0)
    stops = ('statementsummary','endofstatement','transactiontotal','totalwithdrawals','totaldeposits','closingbalance')
    stop = min((w['y'] for w in words if token(w).startswith(stops) and w['y'] > header+.025), default=.99)
    anchors, date_lines = [], []
    for w in sorted(words, key=lambda w:(w['y'],w['x'])):
        if left <= w['x'] < right and header+.006 < w['y'] < stop:
            if date_lines and abs(date_lines[-1][0]['y']-w['y']) < .004:
                date_lines[-1].append(w)
            else:
                date_lines.append([w])
    for line in date_lines:
        line.sort(key=lambda w:w['x'])
        w = dict(line[0], text=''.join(w['text'] for w in line))
        value = re.sub(r'\s+', '', w['text'])
        # Partial dates still anchor an editable row. Never silently discard a
        # transaction because OCR split or misread its year.
        if re.match(r'^(?:[0-9OIl]{1,2}[-/](?:\d{1,2}|[A-Za-z]{3})|\d{4}[-/]\d{1,2}[-/]|\d{3,4}[-/]\d{4}$|\d{8}$)', value):
            anchors.append(w)
    anchors.sort(key=lambda w:w['y'])
    if not anchors:
        warnings.append(f'Page {page_no}: no OCR transaction dates found; check for missing entries.')
        return True
    # Headerless continuation text above the first dated row belongs to the
    # previous narration only when this page has no transaction header.
    if page_no > 1 and not header_words and rows:
        c = fields.index('description')
        continued = [w for w in words if edges[c] <= w['x'] < edges[c+1] and .025 < w['y'] < anchors[0]['y']-.012]
        continued.sort(key=lambda w:(round(w['y'],3),w['x']))
        if continued:
            extra = ' '.join(w['text'] for w in continued)
            rows[-1]['description'] += ' ' + extra
            rows[-1]['ocr_source']['description'] += ' ' + extra
            raw[-1]['Particulars'] += ' ' + extra
    for i, anchor in enumerate(anchors):
        gap = anchors[i+1]['y']-anchor['y'] if i+1 < len(anchors) else (anchor['y']-anchors[i-1]['y'] if i else .04)
        top = anchor['y'] - min(gap*.3,.012)
        bottom = anchors[i+1]['y']-min(gap*.3,.012) if i+1<len(anchors) else min(stop,anchor['y']+max(gap,.025))
        cells = {}
        for field, x0, x1 in zip(fields,edges,edges[1:]):
            items = [w for w in words if x0 <= w['x'] < x1 and top <= w['y'] < bottom]
            items.sort(key=lambda w:(round(w['y'],3),w['x']))
            cells[field] = ' '.join(w['text'] for w in items)
        if re.sub('[^a-z]', '', cells.get('description','').lower()).startswith(('openingbalance','balancebroughtforward','broughtforward')):
            continue
        if re.sub('[^a-z]', '', cells.get('description','').lower()) == 'bf' and all(_number(cells.get(k,''),True) == '0.00' for k in ('debit','credit','amount')):
            continue
        debit, credit = _number(cells.get('debit',''),True), _number(cells.get('credit',''),True)
        issue = ''
        if 'amount' in fields:
            source = cells['amount']
            amount = _number(source)
            direction = cells.get('direction','').strip().upper()
            suffix = re.search(r'\(?\s*(DR|CR)\s*\)?\s*$',source,re.I)
            if suffix: direction = suffix[1].upper()
            kind = 'Payment' if direction == 'DR' else 'Receipt'
            if direction not in ('DR','CR'): issue = 'Amount direction is unreadable. Confirm DR/CR from the PDF.'
        else:
            kind = 'Payment' if debit != '0.00' else 'Receipt'
            amount = debit if kind == 'Payment' else credit
            if debit != '0.00' and credit != '0.00': issue = 'OCR found values in both debit and credit columns.'
            if any(cells.get(k,'').lstrip().startswith('-') for k in ('debit','credit')):
                issue = 'Printed negative amount: confirm the reversal amount and voucher type from the PDF.'
        if any(_number(cells.get(k,''),True) != '0.00' for k in ('sweep','reverse_sweep') if k in fields):
            issue = 'Sweep amount detected. Review the voucher amount and type from the PDF.'
        balance_source = cells.get('balance','')
        side = 'Dr' if re.search(r'\(?\s*DR\s*\)?\s*$',balance_source,re.I) else 'Cr'
        try:
            if numeric(balance_source)[0] < 0: side = 'Dr'
        except ValueError:
            pass
        financial = [w for w in words if top <= w['y'] < bottom and any(edges[n]<=w['x']<edges[n+1] for n,f in enumerate(fields) if f in ('amount','direction','debit','credit','balance'))]
        if any(w['confidence'] < .85 for w in financial):
            issue = issue or 'Low-confidence OCR in a financial field. Verify and save this entry.'
        date = _date(anchor['text'])
        description = cells.get('description','')
        row = dict(date=date,description=description,voucher_type=kind,amount=amount,closing=_number(balance_source),balance_side=side,page=page_no,cheque=cells.get('cheque',''),reference=cells.get('reference',''),source_balance=balance_source,ledger='',ocr_source=cells,ocr_financial_issue=issue)
        rows.append(row)
        # Raw amounts retain OCR text, including signs and direction indicators.
        raw.append(dict(zip(RAW_FIELDS,[date,description,cells.get('cheque') or cells.get('reference',''),cells.get('debit',cells.get('amount','') if kind=='Payment' else ''),cells.get('credit',cells.get('amount','') if kind=='Receipt' else ''),cells.get('sweep',''),cells.get('reverse_sweep',''),balance_source,str(page_no),'1' if side=='Dr' else '0'])))
    return True


def posting_order(rows, raw):
    from statement_parser import parse_date
    from datetime import datetime
    try:
        dates = [datetime.strptime(parse_date(r['date']), '%d/%m/%Y') for r in rows]
        if any(a>b for a,b in zip(dates,dates[1:])) and all(a>=b for a,b in zip(dates,dates[1:])):
            rows.reverse(); raw.reverse()
    except ValueError:
        pass
