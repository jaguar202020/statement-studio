"""Session-local review and export rules for the Streamlit deployment."""
from copy import deepcopy
import unittest
import xml.etree.ElementTree as ET

from converter import extract_pdf, csv_bytes, RAW_FIELDS
from demo import example_pdf
from ocr_parser import _draft_result
from streamlit_review import editor_rows, save_edits, export_ready, sort_by_date, totals


def ocr_demo():
    source=extract_pdf(example_pdf())
    for row in source['transactions']:row['ocr_source']={}
    return _draft_result(source['transactions'],source['raw'],'Canara Bank',1,[])


class StreamlitReviewTests(unittest.TestCase):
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
