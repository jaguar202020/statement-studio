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

    def test_sessions_do_not_share_statement_results(self):
        first=self.app()
        self.button(first,'Try a demonstration').click().run()
        second=self.app()
        self.assertNotIn('result',second.session_state)


if __name__=='__main__':unittest.main()
