"""Session-local review and export rules for the Streamlit deployment."""
from copy import deepcopy
import unittest
import xml.etree.ElementTree as ET

from converter import extract_pdf, csv_bytes, RAW_FIELDS
from demo import example_pdf
from ocr_parser import _draft_result
from streamlit_review import editor_rows, save_edits, export_ready, sort_by_date, totals, balance_checks, apply_ledger


def ocr_demo():
    source=extract_pdf(example_pdf())
    for row in source['transactions']:row['ocr_source']={}
    return _draft_result(source['transactions'],source['raw'],'Canara Bank',1,[])


class StreamlitReviewTests(unittest.TestCase):
    def test_bulk_mapping_only_updates_explicit_matches_and_preserves_raw(self):
        original=extract_pdf(example_pdf())
        updated,count=apply_ledger(original,[2],'Office Rent')
        self.assertEqual(count,1)
        self.assertEqual(updated['transactions'][1]['ledger'],'Office Rent')
        self.assertFalse(updated['transactions'][0].get('ledger'))
        self.assertEqual(updated['raw'],original['raw'])
        self.assertFalse(original['transactions'][1].get('ledger'))
        with self.assertRaises(ValueError):apply_ledger(updated,[2],'Other Ledger')
        replaced,count=apply_ledger(updated,[2],'Other Ledger',overwrite=True)
        self.assertEqual(replaced['transactions'][1]['ledger'],'Other Ledger')
        self.assertIn(b'Other Ledger',export_ready(replaced,'Bank','Suspense'))

    def test_balance_checks_distinguish_missing_opening_and_signed_balances(self):
        result=extract_pdf(example_pdf())
        self.assertEqual(balance_checks(result),['Matches','Matches'])
        result['metadata']['opening']=None
        self.assertEqual(balance_checks(result),['Opening not checked','Matches'])
        result['transactions'][1].update(closing='1300.00',balance_side='Dr')
        self.assertEqual(balance_checks(result)[1],'Balance mismatch')
        result['transactions'][0]['amount']='unreadable'
        self.assertEqual(balance_checks(result),['Invalid financial fields','Opening not checked'])

    def test_page_edits_preserve_all_entries_and_original_raw_csv(self):
        original=extract_pdf(example_pdf())
        raw=csv_bytes(original['raw'],RAW_FIELDS)
        edited=editor_rows(original['transactions'])[1]
        edited.update(description='Supplier & Co',ledger='Supplier Ledger')
        result=save_edits(original,[edited])
        self.assertEqual(len(result['transactions']),2)
        self.assertEqual(result['transactions'][1]['description'],'Supplier & Co')
        self.assertEqual(original['transactions'][1]['description'],'Example supplier payment')
        self.assertEqual(csv_bytes(result['raw'],RAW_FIELDS),raw)
        vouchers=ET.fromstring(export_ready(result,'My Bank','Suspense')).findall('.//VOUCHER')
        self.assertEqual(len(vouchers),2)
        self.assertIn('Supplier Ledger',[v.text for v in vouchers[1].findall('.//LEDGERNAME')])

    def test_text_financial_fields_and_invalid_row_ids_are_rejected(self):
        result=extract_pdf(example_pdf())
        edit=editor_rows(result['transactions'])[0]
        with self.assertRaisesRegex(ValueError,'read-only'):
            save_edits(result,[dict(edit,amount='999.00')])
        with self.assertRaisesRegex(ValueError,'identifier'):
            save_edits(result,[dict(edit,entry=999)])
        with self.assertRaisesRegex(ValueError,'identifier'):
            save_edits(result,[edit,edit])

    def test_ocr_needs_both_row_verification_and_complete_review(self):
        result=ocr_demo()
        result['transactions'][0]['ocr_financial_issue']='Low-confidence amount'
        edits=editor_rows(result['transactions'])
        edits[0]['description']='Edited narration only'
        result=save_edits(result,edits)
        with self.assertRaisesRegex(ValueError,'validation'):
            export_ready(result,'Bank','Suspense',reviewed=True)
        edits[0]['verified']=True
        result=save_edits(result,edits)
        with self.assertRaisesRegex(ValueError,'checkbox'):
            export_ready(result,'Bank','Suspense')
        self.assertEqual(len(ET.fromstring(export_ready(result,'Bank','Suspense',True)).findall('.//VOUCHER')),2)

    def test_bad_ocr_money_stays_editable_but_cannot_export(self):
        result=ocr_demo()
        edits=editor_rows(result['transactions'])
        edits[1]['amount']='unreadable'
        updated=save_edits(result,edits)
        self.assertEqual(updated['transactions'][1]['amount'],'unreadable')
        self.assertIsNone(totals(updated['transactions'])[1])
        with self.assertRaisesRegex(ValueError,'validation'):
            export_ready(updated,'Bank','Suspense',True)

    def test_date_sort_does_not_reorder_raw_extraction(self):
        result=ocr_demo()
        result['transactions'].reverse()
        raw=deepcopy(result['raw'])
        updated=sort_by_date(result)
        self.assertEqual([r['date'] for r in updated['transactions']],['01/04/2025','02/04/2025'])
        self.assertEqual(updated['raw'],raw)


if __name__=='__main__':unittest.main()
