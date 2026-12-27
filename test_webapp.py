"""Hosted API integration checks using invented statements only."""
import io
import json
import os
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from demo import example_pdf
from webapp import application, MAX_BYTES, _CONVERSIONS


def request(path='/', method='GET', data=b'', **headers):
    env={'REQUEST_METHOD':method,'PATH_INFO':path,'SERVER_PORT':'10000','HTTP_HOST':'statement-studio.onrender.com','CONTENT_LENGTH':str(len(data)),'wsgi.input':io.BytesIO(data),**headers}
    captured={}
    def start(status,response_headers):
        captured.update(status=int(status.split()[0]),headers=dict(response_headers))
    with patch.dict(os.environ,{'PUBLIC_ORIGIN':'https://statement-studio.onrender.com'}):
        body=b''.join(application(env,start))
    return captured['status'],captured['headers'],body


class HostedApiTests(unittest.TestCase):
    def test_health_config_and_private_paths(self):
        self.assertEqual(request('/health',HTTP_HOST='internal-health-check')[0],200)
        self.assertEqual(json.loads(request('/api/config')[2]),{'hosted':True})
        for path in ['/converter.py','/../server.py','/.env','/output/raw-transactions.csv']:
            self.assertEqual(request(path)[0],404)
        status,headers,body=request()
        self.assertEqual(status,200)
        self.assertEqual(headers['Cache-Control'],'no-store')
        self.assertIn(b'Documents processed on this server',body)

    def test_host_and_origin_validation(self):
        self.assertEqual(request(HTTP_HOST='evil.example')[0],403)
        self.assertEqual(request(HTTP_ORIGIN='https://evil.example')[0],403)
        self.assertEqual(request(HTTP_ORIGIN='https://statement-studio.onrender.com')[0],200)

    def test_demo_extract_csv_and_xml(self):
        status,_,body=request('/api/example','POST')
        self.assertEqual(status,200)
        result=json.loads(body)
        self.assertEqual(result['metadata']['count'],2)
        self.assertIn('invented',result['warnings'][0]['message'])
        status,_,body=request('/api/extract','POST',example_pdf(),HTTP_X_STATEMENT_BANK='general')
        self.assertEqual(status,200)
        result=json.loads(body)
        for kind in ['raw','normalized','xml']:
            payload=json.dumps({'format':kind,'transactions':result['transactions'],'raw':result['raw']}).encode()
            status,headers,body=request('/api/export','POST',payload)
            self.assertEqual(status,200)
            self.assertIn('attachment',headers['Content-Disposition'])
            if kind=='xml':self.assertEqual(len(ET.fromstring(body).findall('.//VOUCHER')),2)

    def test_limits_invalid_uploads_and_ocr_review(self):
        self.assertEqual(request('/api/extract','POST',b'not PDF')[0],400)
        self.assertEqual(request('/api/extract','POST',CONTENT_LENGTH=str(MAX_BYTES+1))[0],413)
        self.assertEqual(request('/api/export','POST',b'not JSON')[0],400)
        _CONVERSIONS.acquire()
        try:self.assertEqual(request('/api/example','POST')[0],503)
        finally:_CONVERSIONS.release()
        row={'date':'01/04/2025','description':'Synthetic receipt','voucher_type':'Receipt','amount':'100.00','closing':'100.00','balance_side':'Cr','ocr_source':{}}
        payload={'format':'xml','transactions':[row]}
        self.assertEqual(request('/api/export','POST',json.dumps(payload).encode())[0],400)
        payload['ocr_reviewed']=True
        self.assertEqual(request('/api/export','POST',json.dumps(payload).encode())[0],200)
        row['ocr_financial_issue']='Uncertain amount'
        self.assertEqual(request('/api/export','POST',json.dumps(payload).encode())[0],400)


if __name__=='__main__':unittest.main()
