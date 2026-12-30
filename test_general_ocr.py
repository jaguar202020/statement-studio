"""Template-free OCR geometry rules and an actual image-only PDF regression."""
import io
import unittest

from converter import extract_pdf
from general_ocr import OcrPage, read_auto_page
from ocr_parser import _draft_result
from streamlit_review import export_ready, editor_rows, save_edits


def detected(text,x,y,confidence=.99):
    width=max(18,len(text)*7)
    return [[[x,y-6],[x+width,y-6],[x+width,y+6],[x,y+6]],text,confidence]


def detections(headers=True, bad_date=False, low_confidence=False, missing_date=False):
    found=[]
    if headers:
        for text,x in [('Booking Date',70),('Transaction Narration',250),('Debit',560),('Credit',700),('Balance',840)]:
            found.append(detected(text,x,200))
    for date,narration,debit,credit,balance,y in [
        ['O1/O4/2025' if bad_date else '01/04/2025','Customer receipt','','500.00','1500.00',250],
        ['' if missing_date else '02/04/2025','Supplier payment','200.00','','1300.00',300],
        ['03/04/2025','Another receipt','','100.00','1400.00',350],
    ]:
        for text,x in zip([date,narration,debit,credit,balance],[70,250,560,700,840]):
            if text:found.append(detected(text,x,y,.65 if low_confidence and x==840 else .99))
    found.append(detected('End of statement',70,410))
    return found


def automatic_scan_pdf():
    from reportlab.pdfgen import canvas
    import pypdfium2 as pdfium
    stream=io.BytesIO()
    pdf=canvas.Canvas(stream,pagesize=(900,700))
    pdf.setFont('Helvetica-Bold',15)
    pdf.drawString(35,650,'Invented statement - automatic OCR demonstration')
    pdf.setFont('Helvetica',12)
    edges=[35,185,500,625,750]
    for text,x in zip(['Date','Narration','Debit','Credit','Balance'],edges):pdf.drawString(x,590,text)
    for y,values in [(540,['01/04/2025','Customer receipt','','500.00','1500.00']),
                     (490,['02/04/2025','Supplier payment','200.00','','1300.00']),
                     (440,['03/04/2025','Another receipt','','100.00','1400.00'])]:
        for text,x in zip(values,edges):pdf.drawString(x,y,text)
    pdf.drawString(35,380,'End of statement')
    pdf.save()
    doc=pdfium.PdfDocument(stream.getvalue())
    page=doc[0]
    bitmap=page.render(scale=2400/max(page.get_size()))
    image=bitmap.to_pil().convert('RGB').copy()
    bitmap.close();page.close();doc.close()
    scanned=io.BytesIO()
    image.save(scanned,format='PDF',resolution=200)
    image.close()
    return scanned.getvalue()


class GeneralOcrGeometryTests(unittest.TestCase):
    def read(self,**kwargs):
        return read_auto_page(OcrPage(detections(**kwargs),1000,1400),1)

    def test_detects_columns_without_bank_coordinates_and_keeps_review_gate(self):
        rows,raw,_,warnings=self.read()
        self.assertEqual([r['amount'] for r in rows],['500.00','200.00','100.00'])
        self.assertEqual([r['voucher_type'] for r in rows],['Receipt','Payment','Receipt'])
        self.assertEqual(len(raw),3)
        result=_draft_result(rows,raw,'Bank statement',1,warnings)
        with self.assertRaisesRegex(ValueError,'checkbox'):export_ready(result,'Bank','Suspense')
        self.assertIn(b'ENVELOPE',export_ready(result,'Bank','Suspense',reviewed=True))

    def test_unreadable_and_missing_dates_stay_as_blocked_rows(self):
        for option in ['bad_date','missing_date']:
            rows,raw,_,warnings=self.read(**{option:True})
            self.assertEqual(len(rows),3)
            result=_draft_result(rows,raw,'Bank statement',1,warnings)
            with self.assertRaisesRegex(ValueError,'validation'):export_ready(result,'Bank','Suspense',True)

    def test_low_confidence_money_requires_explicit_row_verification(self):
        rows,raw,_,warnings=self.read(low_confidence=True)
        result=_draft_result(rows,raw,'Bank statement',1,warnings)
        result['metadata']['ocr_layout']='auto'
        with self.assertRaisesRegex(ValueError,'validation'):export_ready(result,'Bank','Suspense',True)
        edits=editor_rows(rows)
        for row in edits:row['verified']=True
        updated=save_edits(result,edits)
        self.assertEqual(updated['raw'],raw)
        self.assertEqual(updated['metadata']['ocr_layout'],'auto')
        self.assertIn(b'ENVELOPE',export_ready(updated,'Bank','Suspense',True))

    def test_headerless_continuation_reuses_geometry_but_unsupported_page_stops(self):
        _,_,layout,_=self.read()
        rows,_,_,warnings=read_auto_page(OcrPage(detections(headers=False),1000,1400),2,layout)
        self.assertEqual(len(rows),3)
        self.assertTrue(any('reused' in message for message in warnings))
        with self.assertRaisesRegex(ValueError,'No page was silently skipped'):
            read_auto_page(OcrPage([],1000,1400),3,layout)

    def test_shifting_the_entire_table_preserves_detected_amounts(self):
        found=detections()
        for box,_,_ in found:
            for point in box:point[0]+=45
        rows,_,_,_=read_auto_page(OcrPage(found,1100,1400),1)
        self.assertEqual([r['closing'] for r in rows],['1500.00','1300.00','1400.00'])

    def test_opening_balance_does_not_hide_following_transactions(self):
        found=detections()+[detected('Opening Balance',250,225),detected('1000.00',840,225)]
        rows,_,_,_=read_auto_page(OcrPage(found,1000,1400),1)
        self.assertEqual(len(rows),3)

    def test_additional_financial_column_stays_flagged(self):
        found=detections()
        found.extend([detected('Auto Sweep',935,200),detected('100.00',935,250)])
        rows,raw,_,warnings=read_auto_page(OcrPage(found,1100,1400),1)
        self.assertEqual(raw[0]['Autosweep'],'100.00')
        self.assertIn('sweep',rows[0]['ocr_financial_issue'])
        with self.assertRaises(ValueError):
            export_ready(_draft_result(rows,raw,'Bank statement',1,warnings),'Bank','Suspense',True)

    def test_unknown_ocr_headers_can_use_unique_balance_inference(self):
        found=detections()
        replacements={'Booking Date':'When','Transaction Narration':'Explanation','Debit':'Outgoings','Credit':'Incomings','Balance':'Position'}
        for entry in found:
            if entry[1] in replacements:entry[1]=replacements[entry[1]]
        rows,_,layout,warnings=read_auto_page(OcrPage(found,1000,1400),1)
        self.assertEqual(len(rows),3)
        self.assertTrue(layout['inferred'])
        self.assertTrue(any('inferred' in message for message in warnings))

    def test_printed_time_is_removed_only_when_it_is_valid(self):
        from general_ocr import _date_value
        self.assertEqual(_date_value('01-Apr-2025 23:51:20'),'01/04/2025')
        self.assertEqual(_date_value('01-Apr-2025 29:99:20'),'01-Apr-2025 29:99:20')


class GeneralOcrPixelTests(unittest.TestCase):
    def test_image_only_unknown_bank_pdf_uses_actual_ocr(self):
        try:
            from ocr_parser import _engine
            _engine()
        except (ImportError,ValueError):
            self.skipTest('Install requirements-ocr.txt for pixel OCR tests.')
        result=extract_pdf(automatic_scan_pdf(),bank='general',ocr_bank='auto')
        self.assertTrue(result['metadata']['ocr'])
        self.assertEqual(result['metadata']['ocr_layout'],'auto')
        self.assertEqual(len(result['transactions']),3)
        self.assertEqual([r['amount'] for r in result['transactions']],['500.00','200.00','100.00'])
        with self.assertRaises(ValueError):export_ready(result,'Bank','Suspense')


if __name__=='__main__':unittest.main()
