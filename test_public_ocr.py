"""Real scanned PDFs: draft completeness and strict review/export validation.

Run with OCR dependencies installed. A correct draft row count is not a claim
that all OCR characters were read correctly; uncertain scans remain blocked.
"""
import csv
import io
import json
from pathlib import Path
import unittest

from converter import extract_pdf, csv_bytes, RAW_FIELDS
from ocr_parser import validate_ocr_rows

ROOT = Path(__file__).parent


class OcrValidationTests(unittest.TestCase):
    def test_unreadable_money_and_dates_are_not_exportable(self):
        row = {'date':'27/03/2023','description':'Example','voucher_type':'Receipt','amount':'100000.00','closing':'383613.60','balance_side':'Cr','ocr_source':{}}
        self.assertEqual(validate_ocr_rows([row]), [])
        for field,value in [('amount','1,00.000.00'),('date','17-5ep-e'),('closing','not read')]:
            with self.subTest(field=field):
                self.assertTrue(validate_ocr_rows([dict(row, **{field:value})]))
        after = dict(row, voucher_type='Payment', amount='89812.00', closing='293801.60')
        self.assertEqual(validate_ocr_rows([row, after]), [])
        self.assertTrue(validate_ocr_rows([row, dict(after, closing='293801.61')]))
        self.assertTrue(validate_ocr_rows([dict(row, ocr_financial_issue=True)]))


class PublicOcrDraftTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            from ocr_parser import _engine
            _engine()
        except (ValueError, ImportError):
            raise unittest.SkipTest('Install requirements-ocr.txt to run real OCR regression tests.')
        cls.sources = json.loads((ROOT/'samples/public/SOURCES.json').read_text())

    def test_all_five_public_statement_drafts(self):
        for source in self.sources:
            with self.subTest(bank=source['key']):
                path = ROOT/'samples/public'/source['statement']
                if not path.exists():
                    self.skipTest('Public statement fixtures are unavailable.')
                result = extract_pdf(path.read_bytes(), ocr_bank=source['key'])
                self.assertTrue(result['metadata']['ocr'])
                self.assertEqual(result['metadata']['count'], source['expected_rows'])
                self.assertEqual(len(result['raw']), source['expected_rows'])
                self.assertTrue(all('ocr_source' in t for t in result['transactions']))
                self.assertTrue(any('check every' in w['message'].lower() for w in result['warnings']))
                raw = list(csv.DictReader(io.StringIO(csv_bytes(result['raw'], RAW_FIELDS).decode('utf-8-sig'))))
                self.assertEqual(len(raw), source['expected_rows'])
                if source['key'] == 'sbi':
                    self.assertTrue(result['metadata']['validation_errors'], 'The blurry SBI OCR must remain a review draft.')


if __name__ == '__main__':
    unittest.main()
