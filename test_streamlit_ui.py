"""Streamlit AppTest checks; skipped when Streamlit is not installed."""
from pathlib import Path
import unittest

try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    AppTest=None

from test_streamlit_review import ocr_demo


@unittest.skipIf(AppTest is None,'Install cloud/requirements.txt for Streamlit UI tests.')
class StreamlitInterfaceTests(unittest.TestCase):
    def app(self):
        return AppTest.from_file(str(Path(__file__).parent/'cloud/app.py'),default_timeout=20).run()

    def button(self,app,label):
        return next(button for button in app.button if button.label==label)

    def test_demo_and_new_statement_session_reset(self):
        app=self.app()
        self.assertEqual(len(app.exception),0)
        self.button(app,'Try a demonstration').click().run()
        self.assertEqual(len(app.exception),0)
        self.assertEqual(app.session_state['result']['metadata']['count'],2)
        self.assertEqual(len(app.get('download_button')),3)
        self.button(app,'New statement').click().run()
        self.assertEqual(len(app.exception),0)
        self.assertNotIn('result',app.session_state)

    def test_extract_another_pdf_clears_the_previous_result(self):
        for key in ['another_top','another_bottom']:
            with self.subTest(button=key):
                app=self.app()
                self.button(app,'Try a demonstration').click().run()
                app.button(key=key).click().run()
                self.assertEqual(len(app.exception),0)
                self.assertNotIn('result',app.session_state)
                self.assertTrue(any(b.label=='Extract transactions' for b in app.button))

    def test_ocr_export_gate_and_review_reset_after_save(self):
        app=self.app()
        app.session_state['result']=ocr_demo()
        app.run()
        self.assertEqual(len(app.exception),0)
        self.assertEqual([d.proto.disabled for d in app.get('download_button')],[False,True,True])
        app.checkbox(key='ocr_reviewed').check().run()
        self.assertEqual([d.proto.disabled for d in app.get('download_button')],[False,False,False])
        self.button(app,'Save reviewed entries').click().run()
        self.assertEqual(len(app.exception),0)
        self.assertFalse(app.checkbox(key='ocr_reviewed').value)

    def test_automatic_ocr_is_available_without_a_bank_profile(self):
        app=self.app()
        app.radio(key='mode_auto').set_value('Scanned PDF (OCR)').run()
        self.assertEqual(app.selectbox(key='ocr_layout').value,'auto')
        app.selectbox(key='bank').set_value('canara').run()
        app.radio(key='mode_canara').set_value('Scanned PDF (OCR)').run()
        app.selectbox(key='ocr_layout').set_value('selected').run()
        app.selectbox(key='bank').set_value('general').run()
        app.radio(key='mode_general').set_value('Scanned PDF (OCR)').run()
        self.assertEqual(len(app.exception),0)
        self.assertEqual(app.selectbox(key='ocr_layout').value,'auto')

    def test_sessions_do_not_share_statement_results(self):
        first=self.app()
        self.button(first,'Try a demonstration').click().run()
        second=self.app()
        self.assertNotIn('result',second.session_state)

    def test_bulk_mapping_respects_search_and_reaches_export(self):
        app=self.app()
        self.button(app,'Try a demonstration').click().run()
        app.text_input(key='search').set_value('supplier').run()
        app.text_input(key='bulk_ledger').set_value('Trade Suppliers')
        self.button(app,'Apply ledger to matching entries').click().run()
        self.assertEqual(len(app.exception),0)
        rows=app.session_state['result']['transactions']
        self.assertFalse(rows[0].get('ledger'))
        self.assertEqual(rows[1]['ledger'],'Trade Suppliers')

    def test_financial_issue_navigation_clears_other_filters(self):
        app=self.app()
        draft=ocr_demo()
        draft['transactions'][1]['closing']='1200.00'
        app.session_state['result']=draft
        app.run()
        app.text_input(key='search').set_value('nothing matches').run()
        self.button(app,'Go to first financial issue').click().run()
        self.assertEqual(len(app.exception),0)
        self.assertEqual(app.text_input(key='search').value,'')
        self.assertEqual(app.selectbox(key='review_filter').value,'Financial issues')


if __name__=='__main__':unittest.main()
