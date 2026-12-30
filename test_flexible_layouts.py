"""Bank-independent header and balance-constrained layout tests."""
import io
import unittest

from reportlab.pdfgen import canvas

from converter import extract_pdf
from statement_parser import role, infer_table_rows, table_rows
from test_multibank import statement_pdf


ROWS = [
    ['01/04/2025','Customer transfer','123456789012','','250.00','1250.00'],
    ['02/04/2025','Supplier transfer','123456789013','100.00','','1150.00'],
    ['03/04/2025','Another customer','123456789014','','80.00','1230.00'],
]


def multiline_pdf():
    stream=io.BytesIO()
    pdf=canvas.Canvas(stream,pagesize=(920,700))
    pdf.setFont('Helvetica',12)
    pdf.drawString(30,670,'Other Cooperative Bank')
    edges=[30,140,210,460,550,650,750]
    labels=[('Booking','Date'),('Branch','Code'),('Transaction','Narration'),('Reference','Number'),('Debit','Amount INR'),('Credit','Amount INR'),('Closing','Balance')]
    pdf.setFont('Helvetica',8)
    for x,parts in zip(edges,labels):
        for offset,text in enumerate(parts):pdf.drawString(x,610-13*offset,text)
    for y,row in zip([565,535,505],ROWS):
        date,narration,reference,debit,credit,balance=row
        for x,text in zip(edges,[date,'01234',narration,reference,debit,credit,balance]):
            pdf.drawString(x,y,text)
    pdf.save()
    return stream.getvalue()


class FlexibleLayoutTests(unittest.TestCase):
    def test_semantic_and_typographic_header_variants(self):
        cases={
            'Date of transaction (DD/MM/YYYY)':'date',
            'Booking Date':'date', 'Effective Date':'date',
            'Amount debited (INR)':'debit', 'Amount credited in Rs.':'credit',
            'Withdrawal (Debit)':'debit','Deposit / Credit':'credit',
            'Transaction Details / Narration':'description',
            'Money out':'debit', 'Money in':'credit',
            'Transaction Narration':'description','Particulars / Description':'description',
            'Balance after transaction':'balance', 'Running Bal (Rs.)':'balance',
            'Dr/Cr Indicator':'direction','Descripton':'description','Withdrawl':'debit',
            'Ｄａｔｅ':'date',
        }
        for header,expected in cases.items():
            with self.subTest(header=header):self.assertEqual(role(header),expected)
        for text in ['1234567890','01/04/2025','credit card payment 100','debt','rate','available limit']:
            with self.subTest(not_header=text):self.assertIsNone(role(text))

    def test_reordered_columns_and_unknown_optional_headers(self):
        headers=['Entry details','Amount credited in Rs.','Booking Date','Balance after transaction','Amount debited (INR)','Reference Number']
        rows=[[r[1],r[4],r[0],r[5],r[3],r[2]] for r in ROWS]
        result=extract_pdf(statement_pdf('Federal Bank',headers,rows))
        self.assertEqual([r['amount'] for r in result['transactions']],['250.00','100.00','80.00'])
        self.assertEqual(result['metadata']['closing'],'1230.00')

    def test_multiline_unruled_headers_keep_ignored_columns_separate(self):
        result=extract_pdf(multiline_pdf())
        rows=result['transactions']
        self.assertEqual(len(rows),3)
        self.assertEqual(rows[0]['date'],'01/04/2025')
        self.assertEqual(rows[0]['description'],'Customer transfer')
        self.assertEqual(rows[0]['reference'],'123456789012')
        self.assertEqual(rows[-1]['closing'],'1230.00')
        self.assertFalse(any('does not reconcile' in w['message'] for w in result['warnings']))

    def test_separate_unit_row_is_not_a_transaction(self):
        headers=['Date','Narration','Reference Number','Debit','Credit','Balance']
        mapping,rows=table_rows([headers,['DD/MM/YYYY','','','INR','INR','INR']]+ROWS)
        self.assertEqual(mapping['balance'],5)
        self.assertEqual(rows,ROWS)
        result=extract_pdf(statement_pdf('Other Cooperative Bank',headers,[['DD/MM/YYYY','','','INR','INR','INR']]+ROWS))
        self.assertEqual(len(result['transactions']),3)

    def test_unfamiliar_headers_inferred_from_one_complete_balance_model(self):
        headers=['When','Explanation','Reference Number','Outgoing funds','Incoming funds','Position']
        for rows in [ROWS,list(reversed(ROWS))]:
            result=extract_pdf(statement_pdf('Other Cooperative Bank',headers,rows))
            self.assertTrue(result['metadata']['inferred_layout'])
            self.assertEqual([r['voucher_type'] for r in result['transactions']],['Receipt','Payment','Receipt'])
            self.assertEqual(result['metadata']['closing'],'1230.00')
            self.assertTrue(any('unique running-balance' in w['message'] for w in result['warnings']))

    def test_inference_requires_evidence_and_rejects_ambiguous_models(self):
        headers=['When','Explanation','Reference Number','Outgoing funds','Incoming funds','Position']
        mapping,_=infer_table_rows([headers]+ROWS[:2])
        self.assertIsNone(mapping)
        mapping,_=infer_table_rows(ROWS*3)
        self.assertIsNone(mapping,'Dated data rows must never be consumed as inferred headers.')
        bad=[r.copy() for r in ROWS]
        bad[1][-1]='1190.00'
        mapping,_=infer_table_rows([headers]+bad)
        self.assertIsNone(mapping)
        duplicated=[r+[r[-1]] for r in ROWS]
        with self.assertRaisesRegex(ValueError,'ambiguous'):
            infer_table_rows([headers+['Another position']]+duplicated)

    def test_known_headers_constrain_inference(self):
        # Even reconciling amounts cannot override a bank's explicit Debit and
        # Credit labels. Mislabelled or corrupted input must not be swapped.
        headers=['When','Explanation','Reference Number','Credit','Debit','Position']
        mapping,_=infer_table_rows([headers]+ROWS)
        self.assertIsNone(mapping)

    def test_single_amount_inference_requires_printed_direction(self):
        headers=['When','Memo','Value','Mode','Position']
        rows=[[r[0],r[1],r[3] or r[4],'Dr' if r[3] else 'Cr',r[5]] for r in ROWS]
        result=extract_pdf(statement_pdf('Other Cooperative Bank',headers,rows))
        self.assertEqual([r['voucher_type'] for r in result['transactions']],['Receipt','Payment','Receipt'])
        unsigned=[[r[0],r[1],r[2],r[4]] for r in rows]
        mapping,_=infer_table_rows([['When','Memo','Value','Position']]+unsigned)
        self.assertIsNone(mapping)


if __name__=='__main__':unittest.main()
