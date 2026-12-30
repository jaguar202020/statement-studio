"""Bank-independent OCR layout discovery. Every result is a review draft.

Only OCR boxes from rendered page pixels are used, including for digital PDFs.
No fixed bank coordinates or financial character substitutions are applied.
"""
import re
from datetime import datetime
from statistics import median

from converter import RAW_FIELDS, clean
from statement_parser import aligned_layout, header_spans, infer_table_rows, key, numeric, amounts, parse_date, word_lines


FINANCIAL = {'date','debit','credit','amount','balance','direction','value_date','sweep','reverse_sweep'}
DATE_LIKE = re.compile(r'^(?:[0-9OIl]{1,4}[-/.][0-9A-Za-z]|[0-9OIl]{8}$)',re.I)
FOOTERS = ('statementsummary','endofstatement','transactiontotal','grandtotal','closingbalance',
           'balancecarriedforward','page','thisis','please','generatedon','legends','acronyms')


class OcrPage:
    """Small PDF-word geometry interface shared with the digital detector."""
    def __init__(self, results, width, height):
        scale = 1000/width
        self.width,self.height = 1000,height*scale
        self.bbox = (0,0,self.width,self.height)
        slopes = [(box[1][1]-box[0][1])/(box[1][0]-box[0][0])
                  for box,_,_ in results if box[1][0]-box[0][0] > 60
                  and abs((box[1][1]-box[0][1])/(box[1][0]-box[0][0])) < .12]
        slope = median(slopes) if slopes else 0
        self.words = []
        for box,text,confidence in results:
            x = sum(p[0] for p in box)/4
            y = sum(p[1] for p in box)/4 - slope*x
            h = (max(p[1] for p in box)-min(p[1] for p in box))*scale
            self.words.append({'text':text,'x0':min(p[0] for p in box)*scale,
                               'x1':max(p[0] for p in box)*scale,
                               'top':y*scale,'bottom':y*scale+h/2,
                               'confidence':float(confidence)})
        # OCR boxes on one printed baseline often differ by several pixels.
        # Snap only within half a typical text height, before using the shared
        # PDF line grouper's tighter tolerance. Separate wrapped lines remain.
        tolerance = max(5,min(10,median((w['bottom']-w['top'])*2 for w in self.words)*.55)) if self.words else 5
        lines = []
        for word in sorted(self.words,key=lambda w:w['top']):
            if not lines or word['top']-lines[-1][0]['top'] > tolerance:
                lines.append([word])
            else:
                lines[-1].append(word)
        for line in lines:
            baseline = median(w['top'] for w in line)
            for word in line:
                word['bottom'] += baseline-word['top']
                word['top'] = baseline

    def extract_words(self,**kwargs):
        return self.words


def cells_for_line(line, layout):
    boundaries,mapping = layout['boundaries'],layout['mapping']
    groups = [[] for _ in layout['columns']]
    for word in line:
        x = (word['x0']+word['x1'])/2
        for i,(left,right) in enumerate(zip(boundaries,boundaries[1:])):
            if left <= x < right:
                groups[i].append(word)
                break
    cells = {name:clean(' '.join(w['text'] for w in groups[index])) for name,index in mapping.items()}
    return cells,groups


def discover_layout(page):
    gap = max(4,min(12,median((w['x1']-w['x0'])/max(len(w['text']),1) for w in page.words)*1.4)) if page.words else 8
    layout = aligned_layout(page,header_gap=gap)
    if layout:
        layout['inferred'] = False
        return layout
    # Unfamiliar headings can use the same unique-balance inference as digital
    # PDFs when the OCR has preserved at least three complete dated rows.
    lines = word_lines(page)
    for index,line in enumerate(lines):
        spans = header_spans([line],gap=gap)
        if len(spans) < 4:
            continue
        boundaries = [0]+[(a[2]+b[1])/2 for a,b in zip(spans,spans[1:])]+[page.width]
        provisional = {'columns':spans,'boundaries':boundaries,'mapping':{str(i):i for i in range(len(spans))}}
        header = list(cells_for_line(line,provisional)[0].values())
        body = [list(cells_for_line(part,provisional)[0].values()) for part in lines[index+1:]]
        mapping,_ = infer_table_rows([header]+body)
        if mapping:
            provisional.update(mapping=mapping,lines=lines[index+1:],
                               header_bottom=max(w['bottom'] for w in line),inferred=True)
            return provisional
    return None


def _date_value(value):
    candidates = [clean(value),re.sub(r'\s+','',value)]
    timestamp = re.fullmatch(r'(.+?)\s+(\d{1,2}:\d{2}(?::\d{2})?(?:\s*[AP]M)?)',clean(value),re.I)
    if timestamp:
        for pattern in ('%H:%M:%S','%H:%M','%I:%M:%S %p','%I:%M %p'):
            try:
                datetime.strptime(timestamp[2],pattern)
                candidates.append(timestamp[1])
                break
            except ValueError:
                pass
    for candidate in candidates:
        try:
            return parse_date(candidate)
        except ValueError:
            pass
    return clean(value)


def draft_row(cells, groups, layout, page_no, extra_issue=''):
    issues = [extra_issue] if extra_issue else []
    date = _date_value(cells.get('date',''))
    try:
        debit,credit = amounts(cells)
        kind = 'Payment' if debit else 'Receipt'
        amount = str(debit or credit)
    except ValueError as exc:
        kind = ''
        amount = cells.get('amount') or ' / '.join(cells.get(k,'') for k in ('debit','credit')).strip(' /')
        issues.append(str(exc))
    source_balance = cells.get('balance','')
    try:
        signed,_ = numeric(source_balance)
        closing,side = str(abs(signed)), 'Dr' if signed < 0 else 'Cr'
    except ValueError:
        closing,side = source_balance,''
        issues.append('Read the closing balance and its Dr/Cr side from the PDF.')
    for name,index in layout['mapping'].items():
        if name not in FINANCIAL:
            continue
        left,right = layout['boundaries'][index:index+2]
        for word in groups[index]:
            if word['confidence'] < .90:
                issues.append('Low-confidence financial OCR; check the printed fields.')
            if word['x0'] < left-3 or word['x1'] > right+3:
                issues.append('OCR text crosses a detected column boundary; check the fields.')
    for name in ('sweep','reverse_sweep'):
        if cells.get(name):
            try:
                if numeric(cells[name],blank=True)[0] != 0:
                    issues.append('Additional sweep amount detected. Confirm the complete voucher amount and type from the PDF.')
            except ValueError:
                issues.append('Unreadable sweep amount. Confirm the complete voucher amount and type from the PDF.')
    for index,items in enumerate(groups):
        if index not in layout['mapping'].values() and items:
            value = clean(' '.join(word['text'] for word in items))
            cells[f'unmapped_column_{index+1}'] = value
            if re.fullmatch(r'(?:[₹]|INR|Rs\.?)?\s*-?[\d,]+\.\d{1,2}\s*(?:Dr|Cr)?',value,re.I):
                issues.append('Money-like text found in an unmapped column. Check all financial columns against the PDF.')
    row = {'date':date,'description':cells.get('description',''),'voucher_type':kind,
           'amount':amount,'closing':closing,'balance_side':side,'page':page_no,
           'cheque':cells.get('cheque',''),'reference':cells.get('reference',''),
           'source_balance':source_balance,'ledger':'','ocr_source':dict(cells),
           'ocr_financial_issue':' '.join(dict.fromkeys(issues))}
    raw = dict(zip(RAW_FIELDS,[cells.get('date',''),row['description'],row['cheque'] or row['reference'],
                              cells.get('debit',cells.get('amount','') if kind=='Payment' else ''),
                              cells.get('credit',cells.get('amount','') if kind=='Receipt' else ''),
                              cells.get('sweep',''),cells.get('reverse_sweep',''),source_balance,str(page_no),'1' if side=='Dr' else '0']))
    return row,raw


def read_auto_page(page, page_no, previous=None):
    layout = discover_layout(page)
    carried = layout is None and previous is not None
    if carried:
        layout = dict(previous,lines=word_lines(page),header_bottom=0)
    if layout is None:
        raise ValueError(f'Page {page_no}: automatic OCR could not identify unambiguous transaction columns. Use a clearer statement-only scan, or try the selected bank layout. No page was silently skipped.')
    prepared = []
    for line in layout['lines']:
        cells,groups = cells_for_line(line,layout)
        date = re.sub(r'\s+','',cells.get('date',''))
        text = key(' '.join(w['text'] for w in line))
        looks_date = bool(DATE_LIKE.match(date))
        marker = key(cells.get('description',''))
        if marker in ('bf','openingbalance','balancebroughtforward','broughtforward'):
            try:
                if all(numeric(cells.get(name,''),blank=True)[0] == 0 for name in ('debit','credit','amount')):
                    continue
            except ValueError:
                pass
        if not looks_date and text.startswith(FOOTERS):
            break
        if key(date) in ('date','postdate','postingdate','transactiondate','valuedate','bookingdate'):
            continue
        complete = bool(cells.get('balance') and any(cells.get(k,'').strip(' -—') for k in ('debit','credit','amount')))
        prepared.append({'cells':cells,'groups':groups,'date':looks_date or bool(date and complete), 'complete':complete})
    anchors = [i for i,line in enumerate(prepared) if line['date']]
    if not anchors:
        anchors = [i for i,line in enumerate(prepared) if line['complete']]
    else:
        # Financial rows before the first date or a second complete monetary
        # line within a date band may have lost their date in OCR. Retain them
        # as separate blocked drafts instead of merging or omitting amounts.
        additional = [i for i in range(anchors[0]) if prepared[i]['complete']]
        for n,start in enumerate(anchors):
            stop = anchors[n+1] if n+1 < len(anchors) else len(prepared)
            monetary = [i for i in range(start,stop) if prepared[i]['complete']]
            additional.extend(monetary[1:])
        anchors = sorted(set(anchors+additional))
    if not anchors:
        raise ValueError(f'Page {page_no}: columns were detected, but no transaction rows could be anchored. Use a clearer scan or the selected bank layout. No page was silently skipped.')
    rows,raw = [],[]
    for n,start in enumerate(anchors):
        stop = anchors[n+1] if n+1<len(anchors) else len(prepared)
        cells = {name:'' for name in layout['mapping']}
        groups = [[] for _ in layout['columns']]
        for line in prepared[start:stop]:
            for name,value in line['cells'].items():cells[name] = clean(cells[name]+' '+value)
            for target,items in zip(groups,line['groups']):target.extend(items)
        extra = '' if prepared[start]['date'] else 'Transaction date is missing or unreadable. Read it from the PDF.'
        row,source = draft_row(cells,groups,layout,page_no,extra)
        rows.append(row);raw.append(source)
    notices = []
    if carried:notices.append(f'Page {page_no}: reused the preceding page’s detected columns; verify alignment and row count.')
    if layout.get('inferred'):notices.append(f'Page {page_no}: unfamiliar OCR headers inferred from one running-balance interpretation; verify the column meanings.')
    return rows,raw,layout,notices


def extract_general_ocr(data,password=''):
    from ocr_parser import _engine,_LOCK,_draft_result
    from known_layout_ocr import posting_order
    import pypdfium2 as pdfium
    from PIL import ImageOps
    rows,raw,notices,previous = [],[],[],None
    with _LOCK:
        engine = _engine()
        try:
            document = pdfium.PdfDocument(data,password=password or None)
        except pdfium.PdfiumError as exc:
            raise ValueError('Cannot open this PDF for OCR. Check the file and its password.') from exc
        try:
            count = len(document)
            if not 1 <= count <= 12:
                raise ValueError('Automatic OCR accepts 1 to 12 pages at a time. Split longer scans into statement-only PDFs.')
            for page_no in range(1,count+1):
                page = document[page_no-1]
                bitmap,image = None,None
                try:
                    bitmap = page.render(scale=2400/max(page.get_size()))
                    image = ImageOps.autocontrast(bitmap.to_pil().convert('RGB'),cutoff=1)
                    found,_ = engine(image,use_cls=False)
                    ocr_page = OcrPage(found or [],*image.size)
                    entries,source,previous,warnings = read_auto_page(ocr_page,page_no,previous)
                    rows.extend(entries);raw.extend(source);notices.extend(warnings)
                finally:
                    if image is not None:image.close()
                    if bitmap is not None:bitmap.close()
                    page.close()
        finally:
            document.close()
    if not rows:
        raise ValueError('Automatic OCR found no transaction rows. Try a clearer scan or a selected bank layout.')
    posting_order(rows,raw)
    result = _draft_result(rows,raw,'Bank statement',count,notices)
    result['metadata'].update(ocr_layout='auto',extraction='Automatic OCR (Experimental) — review required')
    return result
