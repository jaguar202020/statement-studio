"""Real-PDF regression checks for Central Bank of India and Bank of Baroda."""
from collections import Counter
from decimal import Decimal
from pathlib import Path
import re
import unittest
import xml.etree.ElementTree as ET

import pdfplumber

from converter import extract_pdf, tally_xml, csv_bytes, RAW_FIELDS, NORMAL_FIELDS
from test_multibank import statement_pdf

ROOT = Path(__file__).parent


class CentralBankHeaderTests(unittest.TestCase):
    def test_account_description_alias_and_placeholder_balance(self):
        headers = ['Post Date', 'Value Date', 'Account Description', 'Debit', 'Credit', 'Balance']
        rows = [['01/04/2025', '01/04/2025', 'Receipt', '', '100.00', '100.00 CR'], ['02/04/2025', '02/04/2025', 'Payment', '150.00', '0.0', '0.0'], ['03/04/2025', '03/04/2025', 'Receipt', '', '100.00', '50.00 CR']]
        result = extract_pdf(statement_pdf('Central Bank of India', headers, rows))
        self.assertEqual(result['transactions'][1]['closing'], '50.00')
        self.assertEqual(result['transactions'][1]['balance_side'], 'Dr')
        self.assertEqual(result['raw'][1]['Balance(INR)'], '0.0')
        rows[-1][-1] = '51.00 CR'
        with self.assertRaisesRegex(ValueError, 'cannot be reconciled from both'):
            extract_pdf(statement_pdf('Central Bank of India', headers, rows))


class RealLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.results = {}
        for bank, filename in [('central', 'AccountStatement_3168786932_Oct26_122514.pdf'), ('baroda', 'OpTransactionHistoryUX525-05-2026.pdf')]:
            path = ROOT / filename
            if not path.exists():
                raise unittest.SkipTest('Real Central Bank / Bank of Baroda fixtures unavailable.')
            cls.results[bank] = extract_pdf(path.read_bytes())

    def test_counts_match_independent_date_pairs_on_every_source_page(self):
        # Count paired posting/value dates directly from PDF words, without the parser.
        for bank, filename in [('central', 'AccountStatement_3168786932_Oct26_122514.pdf'), ('baroda', 'OpTransactionHistoryUX525-05-2026.pdf')]:
            expected = Counter()
            with pdfplumber.open(ROOT / filename) as pdf:
                for page_no, page in enumerate(pdf.pages, 1):
                    boxes = [t.bbox for t in page.find_tables()]
                    words = [w for w in page.extract_words() if w['x0'] < 160 and re.fullmatch(r'\d{2}/\d{2}/\d{4}', w['text']) and any(b[1] <= w['top'] < b[3] for b in boxes)]
                    for word in words:
                        if any(other['x0'] > word['x0'] + 20 and abs(other['top']-word['top']) < 2 for other in words):
                            expected[page_no] += 1
                    page.close()
            actual = Counter(t['page'] for t in self.results[bank]['transactions'])
            self.assertEqual(actual, expected, bank)
        self.assertEqual([len(self.results[k]['transactions']) for k in ['central', 'baroda']], [397, 165])

    def test_totals_and_all_running_balances(self):
        for bank, name, payments, receipts, closing in [
            ('central', 'Central Bank of India', '21045763.61', '20995266.29', '-197219.16'),
            ('baroda', 'Bank of Baroda', '6387701.38', '6424311.87', '-2499999.43'),
        ]:
            result = self.results[bank]
            self.assertEqual(result['metadata']['bank'], name)
            self.assertEqual(result['metadata']['payments'], payments)
            self.assertEqual(result['metadata']['receipts'], receipts)
            self.assertEqual(result['metadata']['closing'], closing)
            self.assertFalse(any('does not reconcile' in w['message'] for w in result['warnings']))
            rows = result['transactions']
            for before, after in zip(rows, rows[1:]):
                before_value = Decimal(before['closing']) * (-1 if before['balance_side'] == 'Dr' else 1)
                after_value = Decimal(after['closing']) * (-1 if after['balance_side'] == 'Dr' else 1)
                change = Decimal(after['amount']) * (-1 if after['voucher_type'] == 'Payment' else 1)
                self.assertEqual(before_value + change, after_value)

    def test_central_zero_source_balances_are_preserved_and_flagged(self):
        result = self.results['central']
        for index, expected in [(23, '118862.84'), (70, '197944.84')]:
            self.assertEqual(result['transactions'][index]['source_balance'], '0.0')
            self.assertEqual(result['transactions'][index]['closing'], expected)
            self.assertEqual(result['transactions'][index]['balance_side'], 'Dr')
            self.assertEqual(result['raw'][index]['Balance(INR)'], '0.0')
            self.assertTrue(any(w['row'] == index+1 and 'both neighboring' in w['message'] for w in result['warnings']))
        self.assertEqual(result['transactions'][19]['cheque'], '117415')

    def test_baroda_centered_amount_and_wrapped_narration(self):
        result = self.results['baroda']
        self.assertEqual(result['metadata']['holder'], 'SHRI RAM STEELS')
        self.assertEqual(result['metadata']['extraction'], 'Bank of Baroda row-band adapter')
        last_two = result['transactions'][-2:]
        self.assertEqual(last_two[0]['amount'], '3579.82')
        self.assertEqual(last_two[0]['description'], '49560500000265:Penal Charge Coll:01-03- 2026 to 31')
        self.assertEqual(last_two[1]['amount'], '437285.00')
        self.assertEqual(result['transactions'][0]['date'], '05/04/2025')
        self.assertEqual(result['transactions'][-1]['date'], '31/03/2026')

    def test_same_csv_schemas_and_balanced_tally_vouchers(self):
        for result in self.results.values():
            self.assertEqual(csv_bytes(result['transactions'], NORMAL_FIELDS).decode('utf-8-sig').splitlines()[0], ','.join(NORMAL_FIELDS))
            self.assertEqual(csv_bytes(result['raw'], RAW_FIELDS).decode('utf-8-sig').splitlines()[0], ','.join(RAW_FIELDS))
            vouchers = ET.fromstring(tally_xml(result['transactions'])).findall('.//VOUCHER')
            self.assertEqual(len(vouchers), len(result['transactions']))
            for row, voucher in zip(result['transactions'], vouchers):
                self.assertEqual(voucher.findtext('NARRATION'), row['description'])
                self.assertEqual(sum(Decimal(n.text) for n in voucher.findall('.//AMOUNT')), 0)


if __name__ == '__main__':
    unittest.main()
