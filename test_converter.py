"""Regression checks against the user-supplied extraction and XML fixtures."""
import csv
from decimal import Decimal
from pathlib import Path
import unittest
import xml.etree.ElementTree as ET

from converter import extract_pdf, tally_xml, csv_bytes, RAW_FIELDS, NORMAL_FIELDS

ROOT = Path(__file__).resolve().parent


class ConversionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not all((ROOT/name).exists() for name in ['Statement_MAR2026_290653566 (2)_unlocked.pdf','raw-transactions (2).csv','normalized-transactions (2).csv','tally_bank_import (1).xml']):
            raise unittest.SkipTest('Private regression fixtures are intentionally not included in GitHub.')
        cls.result = extract_pdf((ROOT / 'Statement_MAR2026_290653566 (2)_unlocked.pdf').read_bytes())

    def test_extraction_matches_both_csv_fixtures(self):
        for filename, actual, fields in [
            ('raw-transactions (2).csv', self.result['raw'], RAW_FIELDS),
            ('normalized-transactions (2).csv', self.result['transactions'], NORMAL_FIELDS),
        ]:
            with (ROOT / filename).open(encoding='utf-8-sig', newline='') as stream:
                expected = list(csv.DictReader(stream))
            self.assertEqual(len(actual), 960)
            self.assertEqual([{key: row[key] for key in fields} for row in actual], expected)
        self.assertEqual(self.result['warnings'], [])
        self.assertTrue(self.result['metadata']['totals_checked'])

    def test_xml_matches_fixture_and_every_voucher_balances(self):
        actual = ET.fromstring(tally_xml(self.result['transactions']))
        expected = ET.parse(ROOT / 'tally_bank_import (1).xml').getroot()
        def signature(element):
            return (element.tag, element.attrib, (element.text or '').strip(), [signature(child) for child in element])
        self.assertEqual(signature(actual), signature(expected))
        for voucher in actual.findall('.//VOUCHER'):
            amounts = [Decimal(entry.findtext('AMOUNT')) for entry in voucher.findall('ALLLEDGERENTRIES.LIST')]
            self.assertEqual(len(amounts), 2)
            self.assertEqual(sum(amounts), 0)

    def test_custom_ledgers_xml_escaping_and_invalid_inputs(self):
        row = dict(self.result['transactions'][0], description='A & B <receipt>', ledger='Customer & Co')
        xml = ET.fromstring(tally_xml([row], 'ICICI & Bank', 'Suspense Account'))
        self.assertEqual(xml.findtext('.//NARRATION'), 'A & B <receipt>')
        self.assertEqual(xml.findall('.//LEDGERNAME')[1].text, 'Customer & Co')
        for updates in [{'amount':'-1'}, {'amount':'NaN'}, {'amount':'1.001'}, {'voucher_type':'Journal'}, {'date':'31/02/2025'}, {'ledger':'Bank Account'}, {'description':'bad\x00text'}]:
            with self.subTest(updates=updates), self.assertRaises(ValueError):
                tally_xml([dict(self.result['transactions'][0], **updates)])
        with self.assertRaises(ValueError):
            tally_xml([row], 'Same', 'same')
        with self.assertRaises(ValueError):
            extract_pdf(b'not a PDF')


if __name__ == '__main__':
    unittest.main()
