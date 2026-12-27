"""Synthetic PDF layout tests, not a claim of real bank-template certification."""
import io
import unittest
import xml.etree.ElementTree as ET

from reportlab.pdfgen import canvas

from converter import extract_pdf, csv_bytes, NORMAL_FIELDS, RAW_FIELDS, tally_xml
from statement_parser import parse_date, numeric, table_rows


def statement_pdf(bank, headers, rows, ruled=True, footer=True):
    """Render real PDF text/tables to exercise pdfplumber end to end."""
    stream = io.BytesIO()
    pdf = canvas.Canvas(stream, pagesize=(900, 700))
    pdf.setFont('Helvetica', 12)
    pdf.drawString(30, 670, bank)
    pdf.setFont('Helvetica', 9)
    pdf.drawString(30, 650, 'Account No: 1234567890')
    pdf.drawString(30, 635, 'Account Holder: Example Trading')
    edges = [30]
    widths = [110 if i == 0 else 235 if i == 1 else 100 for i in range(len(headers))]
    for width in widths:
        edges.append(edges[-1] + width)
    y = 605
    pdf.setFont('Helvetica', 8)
    for values in [headers] + rows:
        height = max(28, max(len(str(v).split('\n')) for v in values) * 12 + 10)
        if ruled:
            for edge in edges:
                pdf.line(edge, y, edge, y - height)
            pdf.line(edges[0], y, edges[-1], y)
            pdf.line(edges[0], y - height, edges[-1], y - height)
        for i, value in enumerate(values):
            for line_no, line in enumerate(str(value).split('\n')):
                pdf.drawString(edges[i] + 5, y - 15 - 12 * line_no, line)
        y -= height
    if footer:
        pdf.drawString(30, y - 30, 'Note: This is a synthetic test fixture.')
    pdf.save()
    return stream.getvalue()


STANDARD_ROWS = [
    ['', 'Opening Balance', '', '', '', '1,000.00 Cr'],
    ['01/04/2025', 'Customer transfer', 'R1', '', '250.00', '1,250.00 Cr'],
    ['02/04/2025', 'Supplier payment', 'R2', '100.00', '', '1,150.00 Cr'],
]


class MultiBankTests(unittest.TestCase):
    def assert_standard(self, result):
        rows = result['transactions']
        self.assertEqual(len(rows), 2)
        self.assertEqual([r['voucher_type'] for r in rows], ['Receipt', 'Payment'])
        self.assertEqual([r['amount'] for r in rows], ['250.00', '100.00'])
        self.assertEqual([r['closing'] for r in rows], ['1250.00', '1150.00'])
        self.assertEqual(result['metadata']['opening'], '1000.00')
        self.assertEqual(result['metadata']['closing'], '1150.00')
        self.assertFalse(any('does not reconcile' in w['message'] for w in result['warnings']))
        self.assertEqual(len(ET.fromstring(tally_xml(rows)).findall('.//VOUCHER')), 2)
        self.assertEqual(csv_bytes(rows, NORMAL_FIELDS).decode('utf-8-sig').splitlines()[0], ','.join(NORMAL_FIELDS))
        self.assertEqual(set(result['raw'][0]), set(RAW_FIELDS))

    def test_ruled_bank_header_variants(self):
        cases = [
            ('HDFC Bank', ['Date', 'Narration', 'Chq./Ref.No.', 'Withdrawal Amt.', 'Deposit Amt.', 'Closing Balance']),
            ('State Bank of India', ['Txn Date', 'Description', 'Ref No./Cheque No.', 'Debit', 'Credit', 'Balance']),
            ('Axis Bank', ['Tran Date', 'Particulars', 'Chq No', 'Debit Amount', 'Credit Amount', 'Balance (INR)']),
            ('Kotak Mahindra Bank', ['Date', 'Narration', 'Chq/Ref No', 'Withdrawal (Dr)', 'Deposit (Cr)', 'Balance']),
            ('Other Cooperative Bank', ['Posting Date', 'Transaction Details', 'Instrument No', 'Paid Out', 'Paid In', 'Running Balance']),
            ('ICICI Bank', ['Transaction Date', 'Remarks', 'Reference No', 'Withdrawals', 'Deposits', 'Balance']),
        ]
        for bank, headers in cases:
            with self.subTest(bank=bank):
                result = extract_pdf(statement_pdf(bank, headers, STANDARD_ROWS))
                self.assert_standard(result)
                if bank != 'Other Cooperative Bank':
                    self.assertEqual(result['metadata']['bank'], bank)
                self.assertEqual(result['metadata']['account'], '1234567890')

    def test_aligned_text_without_table_borders(self):
        headers = ['Date', 'Narration', 'Ref No', 'Debit', 'Credit', 'Balance']
        self.assert_standard(extract_pdf(statement_pdf('HDFC Bank', headers, STANDARD_ROWS, ruled=False)))

    def test_combined_amount_with_direction_column_and_date_formats(self):
        headers = ['Transaction Date', 'Description', 'Amount', 'Dr/Cr', 'Balance']
        rows = [['', 'Opening Balance', '', '', '1000.00'], ['01-Apr-25', 'Customer transfer', '250.00', 'CR', '1250.00'], ['2025-04-02', 'Supplier payment', '100.00', 'DR', '1150.00']]
        self.assert_standard(extract_pdf(statement_pdf('YES Bank', headers, rows)))

    def test_amount_suffixes_and_debit_balances(self):
        headers = ['Date', 'Particulars', 'Amount', 'Balance']
        rows = [['', 'Opening Balance', '', '1,000.00 Dr'], ['01.04.2025', 'Transfer', '250.00 Cr', '750.00 Dr'], ['02.04.2025', 'Payment', '100.00 Dr', '850.00 Dr']]
        result = extract_pdf(statement_pdf('Canara Bank', headers, rows))
        self.assertEqual(result['metadata']['closing'], '-850.00')
        self.assertEqual(result['raw'][-1]['Minus'], '1')
        self.assertFalse(any('does not reconcile' in w['message'] for w in result['warnings']))

    def test_newest_first_and_wrapped_narration(self):
        headers = ['Date', 'Narration', 'Ref No', 'Debit', 'Credit', 'Balance']
        rows = [STANDARD_ROWS[0], STANDARD_ROWS[2], ['01/04/2025', 'Customer\ntransfer', 'R1', '', '250.00', '1250.00']]
        result = extract_pdf(statement_pdf('Axis Bank', headers, rows))
        self.assert_standard(result)
        self.assertEqual(result['transactions'][0]['description'], 'Customer transfer')
        self.assertIn('Newest first', result['metadata']['source_order'])

    def test_continuation_and_repeated_header(self):
        headers = ['Date', 'Description', 'Ref No', 'Debit', 'Credit', 'Balance']
        rows = [STANDARD_ROWS[0], STANDARD_ROWS[1], ['', 'continued narration', '', '', '', ''], headers, STANDARD_ROWS[2], ['Total', '', '', '100.00', '250.00', '']]
        result = extract_pdf(statement_pdf('Federal Bank', headers, rows))
        self.assert_standard(result)
        self.assertEqual(result['transactions'][0]['description'], 'Customer transfer continued narration')

    def test_ambiguous_unsigned_amount_and_missing_date_rejected(self):
        with self.assertRaisesRegex(ValueError, 'ambiguous'):
            extract_pdf(statement_pdf('HDFC Bank', ['Date', 'Narration', 'Amount', 'Balance'], [['01/04/2025', 'Transfer', '250.00', '1250.00']]))
        with self.assertRaisesRegex(ValueError, 'Undated'):
            extract_pdf(statement_pdf('Axis Bank', ['Date', 'Narration', 'Ref No', 'Debit', 'Credit', 'Balance'], [STANDARD_ROWS[0], ['', 'Transfer', '', '', '250.00', '1250.00']]))

    def test_balance_mismatch_is_reported(self):
        rows = [STANDARD_ROWS[0], STANDARD_ROWS[1], ['02/04/2025', 'Payment', '', '100.00', '', '1100.00']]
        result = extract_pdf(statement_pdf('Union Bank of India', ['Date', 'Narration', 'Ref No', 'Debit', 'Credit', 'Balance'], rows))
        self.assertTrue(any(w['row'] == 2 and 'does not reconcile' in w['message'] for w in result['warnings']))

    def test_unrecognized_layout_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'No supported transaction layout'):
            extract_pdf(statement_pdf('Bank', ['Something', 'Else'], [['A', 'B']]))

    def test_split_header_and_parsing_primitives(self):
        mapping, rows = table_rows([['Date', 'Transaction', 'Debit', 'Credit', 'Closing'], ['', 'Details', 'Amount', 'Amount', 'Balance'], ['01/04/2025', 'X', '1', '', '9']])
        self.assertEqual(mapping['description'], 1)
        self.assertEqual(len(rows), 1)
        self.assertEqual(parse_date('1 April 2025'), '01/04/2025')
        self.assertEqual(numeric('(1,234.50)')[0], -1234.5)


if __name__ == '__main__':
    unittest.main()
