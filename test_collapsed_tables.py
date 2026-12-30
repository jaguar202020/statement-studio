"""Invented PDFs for merged body-cell recovery, independent of bank branding."""
import io
import unittest
from unittest.mock import patch

from reportlab.pdfgen import canvas
from reportlab.lib.pdfencrypt import StandardEncryption

from converter import extract_pdf
from statement_parser import aligned_rows


def collapsed_pdf(bank='IndusInd Bank', encrypted=False, bad_amount=False):
    stream=io.BytesIO()
    encryption=StandardEncryption('example-pass') if encrypted else None
    pdf=canvas.Canvas(stream,pagesize=(900,700),encrypt=encryption)
    pdf.setFont('Helvetica',12)
    pdf.drawString(30,665,bank)
    # A full-width body cell with individual column headers is common in
    # rounded-border statements. Include a nonzero crop origin deliberately.
    edges=[60,170,405,505,605,705,835]
    top,header,bottom=600,570,400
    pdf.rect(edges[0],bottom,edges[-1]-edges[0],top-bottom)
    pdf.line(edges[0],header,edges[-1],header)
    for edge in edges[1:-1]:pdf.line(edge,header,edge,top)
    pdf.setFont('Helvetica',9)
    for i,label in enumerate(['Date','Particulars','Chq No/Ref No','Withdrawal','Deposit','Balance']):
        pdf.drawString(edges[i]+5,580,label)
    for y,values in [(540,['2025-04-02','Supplier transfer','R2','unreadable' if bad_amount else '100','','1150']),
                     (490,['2025-04-01','Customer transfer','R1','','250','1250'])]:
        for i,value in enumerate(values):pdf.drawString(edges[i]+5,y,value)
    pdf.drawString(edges[1]+5,475,'wrapped narration')
    pdf.drawString(60,350,'Acronyms and explanatory footer outside the transaction table')
    pdf.save()
    return stream.getvalue()


class CollapsedTableTests(unittest.TestCase):
    def test_recovery_across_banks_preserves_amounts_references_and_narration(self):
        for bank in ['IndusInd Bank','Federal Bank','Other Cooperative Bank']:
            with self.subTest(bank=bank):
                result=extract_pdf(collapsed_pdf(bank))
                rows=result['transactions']
                self.assertEqual(len(rows),2)
                self.assertIn('recovered merged PDF table',result['metadata']['extraction'])
                self.assertEqual([r['date'] for r in rows],['01/04/2025','02/04/2025'])
                self.assertEqual([r['amount'] for r in rows],['250.00','100.00'])
                self.assertEqual([r['cheque'] for r in rows],['R1','R2'])
                self.assertEqual(rows[0]['description'],'Customer transfer wrapped narration')
                self.assertFalse(any('does not reconcile' in w['message'] for w in result['warnings']))

    def test_encrypted_pdf_uses_supplied_password(self):
        data=collapsed_pdf(encrypted=True)
        self.assertEqual(len(extract_pdf(data,password='example-pass')['transactions']),2)
        with self.assertRaisesRegex(ValueError,'password'):extract_pdf(data,password='wrong')

    def test_recovery_does_not_guess_unreadable_money(self):
        with self.assertRaisesRegex(ValueError,'Invalid monetary value'):
            extract_pdf(collapsed_pdf(bad_amount=True))

    def test_recovery_rejects_missing_date_anchors(self):
        def omit_one(page):
            mapping,rows=aligned_rows(page)
            return mapping,rows[1:]
        with patch('statement_parser.aligned_rows',side_effect=omit_one):
            with self.assertRaisesRegex(ValueError,'preserve every dated row'):
                extract_pdf(collapsed_pdf())


if __name__=='__main__':unittest.main()
