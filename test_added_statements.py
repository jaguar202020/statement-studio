"""Real-layout regressions plus explicit bank-selection safety checks."""
import os
from collections import Counter
from decimal import Decimal
from pathlib import Path
import unittest
import xml.etree.ElementTree as ET

from bank_profiles import BANK_PROFILES
from converter import extract_pdf, tally_xml, csv_bytes, RAW_FIELDS, NORMAL_FIELDS
from statement_parser import numeric
from test_multibank import statement_pdf, STANDARD_ROWS

ROOT = Path(__file__).parent
FIXTURES = {
    'union': ('64412XXXX_DownloadStatement_1792219450.pdf', 568, '818908.98', '857946.00', '39637.98'),
    'canara': ('CANARA BANK OF INDIA.pdf', 162, '612264.50', '600749.11', '8.96'),
    'pnb': ('PNBONE_mPassbook_075942_1-10-2024_31-3-2025_9763XXXXXXXX0284_unlocked.pdf', 798, '7651301.17', '7647699.15', '6945.42'),
    'boi': ('Statement-XX0392.pdf', 870, '927408.56', '950275.16', '24645.81'),
}


class AddedStatementTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.results = {}
        for bank, (filename, *_) in FIXTURES.items():
            password = os.environ.get('STATEMENT_PDF_PASSWORD', '') if bank == 'union' else ''
            if (ROOT / filename).exists() and (bank != 'union' or password):
                cls.results[bank] = extract_pdf((ROOT / filename).read_bytes(), password=password, bank=bank)
        if not cls.results:
            raise unittest.SkipTest('Private statement fixtures are intentionally not included in GitHub.')

    def test_counts_totals_and_every_balance(self):
        self.assertTrue(self.results, 'No real fixtures available')
        for bank, result in self.results.items():
            _, count, payments, receipts, closing = FIXTURES[bank]
            with self.subTest(bank=bank):
                self.assertEqual(result['metadata']['bank'], BANK_PROFILES[bank]['name'])
                self.assertEqual(len(result['transactions']), count)
                self.assertEqual([result['metadata'][key] for key in ('payments', 'receipts', 'closing')], [payments, receipts, closing])
                self.assertFalse(any('does not reconcile' in w['message'] for w in result['warnings']))
                rows = result['transactions']
                for before, after in zip(rows, rows[1:]):
                    signed = lambda r: Decimal(r['closing']) * (-1 if r['balance_side'] == 'Dr' else 1)
                    change = Decimal(after['amount']) * (-1 if after['voucher_type'] == 'Payment' else 1)
                    self.assertEqual(signed(before) + change, signed(after))

    def test_headerless_pages_and_reversed_order(self):
        if 'pnb' not in self.results:
            self.skipTest('PNB fixture unavailable')
        pnb = self.results['pnb']
        self.assertEqual([Counter(t['page'] for t in pnb['transactions'])[i] for i in range(1,24)], [13,35,33,34,35,35,35,37,37,36,36,42,39,37,35,36,36,35,35,36,39,36,26])
        self.assertEqual(pnb['transactions'][0]['date'], '01/10/2024')
        self.assertEqual(pnb['transactions'][-1]['date'], '31/03/2025')
        if 'union' in self.results:
            self.assertEqual([Counter(t['page'] for t in self.results['union']['transactions'])[i] for i in range(1,23)], [14]+[27]*20+[14])

    def test_canara_printed_reversal_is_preserved(self):
        if 'canara' not in self.results:
            self.skipTest('Canara fixture unavailable')
        result = self.results['canara']
        self.assertEqual(result['raw'][144]['Deposits'], '-2,000.00')
        self.assertEqual(result['transactions'][144]['amount'], '2000.00')
        self.assertEqual(result['transactions'][144]['voucher_type'], 'Receipt')
        self.assertTrue(any(w['row'] == 145 and 'negative sign' in w['message'] for w in result['warnings']))

    def test_boi_preserves_entries_outside_header_period(self):
        if 'boi' not in self.results:
            self.skipTest('BOI fixture unavailable')
        result = self.results['boi']
        self.assertEqual(result['transactions'][-1]['date'], '01/04/2025')
        self.assertEqual(sum(t['date'] == '01/04/2025' for t in result['transactions']), 5)
        self.assertTrue(any('5 source transaction(s) fall outside' in w['message'] for w in result['warnings']))

    def test_same_csv_schemas_and_balanced_xml(self):
        for result in self.results.values():
            for rows, fields in [(result['raw'], RAW_FIELDS), (result['transactions'], NORMAL_FIELDS)]:
                self.assertEqual(csv_bytes(rows, fields).decode('utf-8-sig').splitlines()[0], ','.join(fields))
            vouchers = ET.fromstring(tally_xml(result['transactions'])).findall('.//VOUCHER')
            self.assertEqual(len(vouchers), len(result['transactions']))
            for row, voucher in zip(result['transactions'], vouchers):
                self.assertEqual(voucher.findtext('NARRATION'), row['description'])
                self.assertEqual(sum(Decimal(n.text) for n in voucher.findall('.//AMOUNT')), 0)


class BankSelectionTests(unittest.TestCase):
    def test_general_unknown_bank_and_catalog(self):
        result = extract_pdf(statement_pdf('Example Bank', ['Date','Particulars','Reference','Debit','Credit','Balance'], STANDARD_ROWS), bank='general')
        self.assertTrue(result['metadata']['experimental'])
        self.assertIn('General (Experimental)', result['warnings'][0]['message'])
        self.assertEqual(len(result['transactions']), 2)
        html = (ROOT / 'web/index.html').read_text(encoding='utf-8')
        for bank in [*BANK_PROFILES, 'auto', 'general']:
            self.assertIn(f'value="{bank}"', html)
        self.assertEqual(sum(p['text'] for p in BANK_PROFILES.values()), 8)

    def test_invalid_and_conflicting_selections(self):
        with self.assertRaisesRegex(ValueError, 'Choose a supported bank'):
            extract_pdf(b'', bank='invalid')
        with self.assertRaisesRegex(ValueError, 'must match'):
            extract_pdf(b'', bank='general', ocr_bank='hdfc')
        pdf = statement_pdf('Canara Bank', ['Date','Particulars','Reference','Debit','Credit','Balance'], STANDARD_ROWS)
        with self.assertRaisesRegex(ValueError, 'matching bank'):
            extract_pdf(pdf, bank='pnb')

    def test_negative_reversal_requires_both_neighbors(self):
        rows = [['01/01/2025','Receipt','','100.00','100.00'], ['02/01/2025','UPI/REV/ABC','','-200.00','300.00'], ['03/01/2025','Payment','200.00','','100.00']]
        headers = ['Date','Particulars','Withdrawals','Deposits','Balance']
        self.assertEqual(extract_pdf(statement_pdf('Canara Bank', headers, rows))['transactions'][1]['amount'], '200.00')
        rows[-1][-1] = '101.00'
        with self.assertRaisesRegex(ValueError, 'both neighboring'):
            extract_pdf(statement_pdf('Canara Bank', headers, rows))

    def test_parenthesized_direction(self):
        self.assertEqual(numeric('3,000.00(Cr)'), (Decimal('3000.00'), 'Cr'))
        self.assertEqual(numeric('70.00(Dr)'), (Decimal('-70.00'), 'Dr'))


if __name__ == '__main__':
    unittest.main()
