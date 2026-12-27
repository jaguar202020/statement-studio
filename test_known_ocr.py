"""Image-only regressions for the eight supplied text layouts."""
from collections import Counter
import io
import os
from pathlib import Path
import unittest

from bank_profiles import BANK_PROFILES
from converter import extract_pdf
from known_layout_ocr import LAYOUTS, read_page
from ocr_parser import validate_ocr_rows

ROOT = Path(__file__).parent
SOURCES = {
    'icici': ('Statement_MAR2026_290653566 (2)_unlocked.pdf', [11,18]),
    'indusind': ('259999027711_1790582034492.pdf', [6,11]),
    'central': ('AccountStatement_3168786932_Oct26_122514.pdf', [35,49]),
    'baroda': ('OpTransactionHistoryUX525-05-2026.pdf', [30,40]),
    'canara': ('CANARA BANK OF INDIA.pdf', [9,16]),
    'union': ('64412XXXX_DownloadStatement_1792219450.pdf', [14,27]),
    'pnb': ('PNBONE_mPassbook_075942_1-10-2024_31-3-2025_9763XXXXXXXX0284_unlocked.pdf', [13,35]),
    'boi': ('Statement-XX0392.pdf', [13,23]),
}


def box(text, x, y, confidence=.99):
    return dict(text=text,x=x,y=y,confidence=confidence)


class KnownOcrRulesTests(unittest.TestCase):
    def test_all_bank_choices_enable_ocr(self):
        self.assertEqual(len(LAYOUTS), 8)
        self.assertTrue(all(p['ocr'] for p in BANK_PROFILES.values()))

    def union_row(self, amount='100.00(Cr)', date=('01-04-', '2026')):
        words=[box('Date',.08,.44),box(date[0],.065,.50),box(date[1],.105,.501),box('Transfer',.40,.50),box(amount,.78,.50),box('100.00(Cr)',.90,.50)]
        rows=[];raw=[];warnings=[]
        read_page(words,'union',1,rows,raw,warnings)
        return rows,raw

    def test_fragmented_dates_and_parenthesized_directions(self):
        rows,raw=self.union_row()
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['date'],'01/04/2026')
        self.assertEqual(rows[0]['voucher_type'],'Receipt')
        self.assertEqual(rows[0]['amount'],'100.00')
        self.assertEqual(raw[0]['Deposits'],'100.00(Cr)')
        self.assertEqual(validate_ocr_rows(rows),[])

    def test_unreadable_date_and_missing_direction_stay_blocked(self):
        rows,_=self.union_row(amount='100.00',date=('01-04-2','2026'))
        self.assertEqual(len(rows),1)
        self.assertTrue(validate_ocr_rows(rows))
        self.assertIn('direction',rows[0]['ocr_financial_issue'])

    def test_missing_date_separator_retains_a_blocked_draft_row(self):
        rows,_=self.union_row(date=('0104/2026',''))
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['date'],'0104/2026')
        self.assertTrue(validate_ocr_rows(rows))

    def test_negative_reversal_requires_explicit_correction(self):
        rows=[];raw=[];warnings=[]
        words=[box('Date',.06,.34),box('01/04/2025',.06,.40),box('UPI/REV/test',.30,.40),box('-200.00',.80,.40),box('300.00',.93,.40)]
        read_page(words,'canara',1,rows,raw,warnings)
        self.assertEqual(raw[0]['Deposits'],'-200.00')
        self.assertTrue(validate_ocr_rows(rows))
        rows[0]['ocr_corrected']=True
        self.assertEqual(validate_ocr_rows(rows),[])


class RasterizedLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ocr_parser import _engine
        try: _engine()
        except (ValueError,ImportError): raise unittest.SkipTest('Install requirements-ocr.txt for image-only OCR tests.')

    def test_image_only_demo_retains_both_rows_when_date_ocr_degrades(self):
        from reportlab.pdfgen import canvas
        import pypdfium2 as pdfium
        stream=io.BytesIO()
        pdf=canvas.Canvas(stream,pagesize=(595,842))
        pdf.setFont('Helvetica-Bold',15)
        pdf.drawString(20,790,'Demonstration - invented transactions')
        pdf.setFont('Helvetica',9)
        edges=[.025,.125,.58,.735,.875,.99]
        for field,x in zip(['Date','Particulars','Withdrawals','Deposits','Balance'],edges):
            pdf.drawString(x*595+2,842*(1-.34),field)
        for y,row in [(.40,['01/04/2025','Example receipt','','500.00','1500.00']),(.45,['02/04/2025','Example payment','200.00','','1300.00'])]:
            for value,x in zip(row,edges):pdf.drawString(x*595+2,842*(1-y),value)
        pdf.save()
        document=pdfium.PdfDocument(stream.getvalue())
        page=document[0]
        bitmap=page.render(scale=2400/max(page.get_size()))
        image=bitmap.to_pil().convert('RGB').copy()
        bitmap.close();page.close();document.close()
        scanned=io.BytesIO()
        image.save(scanned,format='PDF',resolution=200)
        image.close()
        result=extract_pdf(scanned.getvalue(),bank='canara',ocr_bank='canara')
        self.assertEqual(len(result['transactions']),2)
        self.assertEqual([(r['voucher_type'],r['amount']) for r in result['transactions']], [('Receipt','500.00'),('Payment','200.00')])
        if [r['closing'] for r in result['transactions']] != ['1500.00','1300.00']:
            self.assertTrue(result['metadata']['validation_errors'],'Misread balances must remain a blocked draft.')
        # Any misread date must remain blocked, never guessed or dropped.
        from statement_parser import parse_date
        for row in result['transactions']:
            try:parse_date(row['date'])
            except ValueError:self.assertTrue(validate_ocr_rows([row]))

    def test_first_and_continuation_pages_for_all_eight(self):
        import pdfplumber
        import pypdfium2 as pdfium
        from pypdf import PdfReader, PdfWriter
        from statement_parser import extract_generic
        for bank,(filename,counts) in SOURCES.items():
            with self.subTest(bank=bank):
                path=ROOT/filename
                if not path.exists(): continue
                password=os.environ.get('STATEMENT_PDF_PASSWORD','') if bank=='union' else ''
                if bank=='union' and not password: continue
                reader=PdfReader(path)
                if reader.is_encrypted: self.assertTrue(reader.decrypt(password))
                writer=PdfWriter()
                for p in reader.pages[:2]: writer.add_page(p)
                text_pdf=io.BytesIO();writer.write(text_pdf)
                expected=extract_generic(text_pdf.getvalue())
                document=pdfium.PdfDocument(text_pdf.getvalue());images=[]
                try:
                    for page in document:
                        bitmap=page.render(scale=2400/max(page.get_size()))
                        images.append(bitmap.to_pil().convert('RGB').copy())
                        bitmap.close();page.close()
                finally: document.close()
                scanned=io.BytesIO()
                images[0].save(scanned,format='PDF',save_all=True,append_images=images[1:],resolution=200)
                for image in images: image.close()
                with pdfplumber.open(io.BytesIO(scanned.getvalue())) as pdf:
                    self.assertTrue(all(not page.extract_text() for page in pdf.pages))
                result=extract_pdf(scanned.getvalue(),bank=bank,ocr_bank=bank)
                self.assertTrue(result['metadata']['ocr'])
                self.assertEqual([Counter(r['page'] for r in result['transactions'])[p] for p in (1,2)],counts)
                self.assertEqual(len(result['raw']),sum(counts))
                # Compare accounting fields with independently extracted source
                # text; OCR character errors must remain reviewable drafts.
                signature=lambda r:(r['voucher_type'],r['amount'],r['closing'],r['balance_side'])
                target=Counter(signature(r) for r in expected['transactions'])
                actual=Counter(signature(r) for r in result['transactions'])
                self.assertGreaterEqual(sum((target & actual).values())/sum(counts),.90)
                self.assertTrue(all('ocr_source' in r for r in result['transactions']))
                print(f'  {bank}: {sum(counts)} image-only rows checked',flush=True)


if __name__=='__main__': unittest.main()
