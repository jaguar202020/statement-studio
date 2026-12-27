"""Regression coverage for the supplied IndusInd PDF and its source anomalies."""
from decimal import Decimal
from pathlib import Path
import unittest
import xml.etree.ElementTree as ET

from converter import extract_pdf, tally_xml
from test_multibank import statement_pdf


class ReferenceAndBalanceTests(unittest.TestCase):
    def test_separate_reference_and_cheque_are_preserved(self):
        headers = ['Date', 'Particulars', 'Ref No', 'Chq No', 'Withdrawal', 'Deposit', 'Balance']
        rows = [['', 'Opening Balance', '', '', '', '', '1000.00'], ['2025/04/01', 'Cheque payment', 'R123', '987', '100.00', '-', '900.00']]
        result = extract_pdf(statement_pdf('IndusInd Bank', headers, rows))
        self.assertEqual(result['transactions'][0]['reference'], 'R123')
        self.assertEqual(result['transactions'][0]['cheque'], '987')
        self.assertEqual(result['raw'][0]['Chq.No.'], '987 / Ref: R123')

    def test_slash_balance_requires_agreement_from_both_neighbors(self):
        headers = ['Date', 'Description', 'Debit', 'Credit', 'Balance']
        rows = [['', 'Opening Balance', '', '', '1000.00'], ['01/04/2025', 'Receipt', '', '250.00', '1250.00'], ['02/04/2025', 'Payment', '1500.00', '', '/250.00'], ['03/04/2025', 'Refund', '', '500.00', '250.00']]
        result = extract_pdf(statement_pdf('IndusInd Bank', headers, rows))
        self.assertEqual(result['transactions'][1]['closing'], '250.00')
        self.assertEqual(result['transactions'][1]['balance_side'], 'Dr')
        self.assertEqual(result['raw'][1]['Balance(INR)'], '/250.00')
        self.assertTrue(any(w['row'] == 2 and 'both neighboring' in w['message'] for w in result['warnings']))
        rows[-1][-1] = '251.00'
        with self.assertRaisesRegex(ValueError, 'cannot be reconciled from both'):
            extract_pdf(statement_pdf('IndusInd Bank', headers, rows))
        with self.assertRaisesRegex(ValueError, 'both sides'):
            extract_pdf(statement_pdf('IndusInd Bank', headers, rows[:-1]))

    def test_backdated_posting_keeps_balance_confirmed_sequence(self):
        headers = ['Date', 'Description', 'Debit', 'Credit', 'Balance']
        rows = [['', 'Opening Balance', '', '', '1000.00'], ['01/04/2025', 'Receipt', '', '250.00', '1250.00'], ['03/04/2025', 'Payment', '100.00', '', '1150.00'], ['02/04/2025', 'Backdated payment', '50.00', '', '1100.00']]
        result = extract_pdf(statement_pdf('IndusInd Bank', headers, rows))
        self.assertEqual([t['date'] for t in result['transactions']], ['01/04/2025', '03/04/2025', '02/04/2025'])
        self.assertTrue(any('printed transaction dates' in w['message'] for w in result['warnings']))
        rows[-1][-1] = '1101.00'
        with self.assertRaisesRegex(ValueError, 'unambiguous posting sequence'):
            extract_pdf(statement_pdf('IndusInd Bank', headers, rows))


class SuppliedIndusIndTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture = Path(__file__).parent / '259999027711_1790582034492.pdf'
        if not fixture.exists():
            raise unittest.SkipTest('Supplied IndusInd regression PDF is unavailable.')
        cls.result = extract_pdf(fixture.read_bytes())

    def test_counts_totals_and_posting_balances(self):
        result = self.result
        self.assertEqual(result['metadata']['bank'], 'IndusInd Bank')
        self.assertEqual(result['metadata']['pages'], 90)
        self.assertEqual(len(result['transactions']), 1064)
        self.assertEqual(len(result['raw']), 1064)
        self.assertEqual(result['metadata']['payments'], '43474683.98')
        self.assertEqual(result['metadata']['receipts'], '44074688.82')
        self.assertEqual(result['metadata']['closing'], '600004.84')
        self.assertIsNone(result['metadata']['opening'])
        rows = result['transactions']
        for before, after in zip(rows, rows[1:]):
            signed_before = Decimal(before['closing']) * (-1 if before['balance_side'] == 'Dr' else 1)
            signed_after = Decimal(after['closing']) * (-1 if after['balance_side'] == 'Dr' else 1)
            delta = Decimal(after['amount']) * (-1 if after['voucher_type'] == 'Payment' else 1)
            self.assertEqual(signed_before + delta, signed_after)
        self.assertFalse(any('does not reconcile' in w['message'] for w in result['warnings']))

    def test_source_anomaly_and_page_continuations(self):
        result = self.result
        anomaly = result['transactions'][486]
        self.assertEqual(anomaly['source_balance'], '/101706.99')
        self.assertEqual(anomaly['balance_side'], 'Dr')
        self.assertEqual(result['raw'][486]['Balance(INR)'], '/101706.99')
        self.assertTrue(any(w['row'] == 487 and 'both neighboring' in w['message'] for w in result['warnings']))
        split = next(t for t in result['transactions'] if t['reference'] == 'S12086901')
        self.assertEqual(split['description'], 'N/AXOMB08991979444/UTIB0004799/A MIT DINE')
        # The same reference legitimately occurs in more than one transaction.
        self.assertEqual(len([t for t in result['transactions'] if t['reference'] == 'S51945606']), 2)
        self.assertEqual(result['transactions'][0]['description'], 'Initial Funding Credit - 34-28077')

    def test_every_generated_voucher_balances(self):
        root = ET.fromstring(tally_xml(self.result['transactions']))
        vouchers = root.findall('.//VOUCHER')
        self.assertEqual(len(vouchers), 1064)
        for voucher in vouchers:
            self.assertEqual(sum(Decimal(e.text) for e in voucher.findall('.//AMOUNT')), 0)


if __name__ == '__main__':
    unittest.main()
