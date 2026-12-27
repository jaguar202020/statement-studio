"""Hosted WSGI application. Uploaded financial data is not persisted."""
import json
import os
from http import HTTPStatus
from pathlib import Path
import threading
from urllib.parse import urlsplit
from converter import extract_pdf, tally_xml, csv_bytes, NORMAL_FIELDS, RAW_FIELDS

ROOT = Path(__file__).resolve().parent
MAX_BYTES = 20 * 1024 * 1024
_CONVERSIONS = threading.BoundedSemaphore(1)
SECURITY_HEADERS = [('Cache-Control','no-store'),('X-Content-Type-Options','nosniff'),('Referrer-Policy','no-referrer'),('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")]


def response(status, value, content_type='application/json; charset=utf-8', filename=None):
    body = value if isinstance(value,bytes) else json.dumps(value).encode('utf-8')
    headers = [('Content-Type',content_type),('Content-Length',str(len(body))),*SECURITY_HEADERS]
    if filename:
        headers.append(('Content-Disposition',f'attachment; filename="{filename}"'))
    return status,headers,body


def route(env):
    method,path = env['REQUEST_METHOD'],env.get('PATH_INFO','/')
    if method in ('GET','HEAD') and path=='/health':
        return response(200,{'status':'ok'})
    origin = os.environ.get('PUBLIC_ORIGIN','').rstrip('/')
    if not origin and os.environ.get('RENDER_EXTERNAL_HOSTNAME'):
        origin = 'https://'+os.environ['RENDER_EXTERNAL_HOSTNAME']
    host,port = env.get('HTTP_HOST',''),env.get('SERVER_PORT','10000')
    public_host = urlsplit(origin).netloc
    if host not in {public_host,f'127.0.0.1:{port}',f'localhost:{port}'} or not host:
        return response(403,{'error':'This hostname is not configured for this application.'})
    if env.get('HTTP_ORIGIN') and env['HTTP_ORIGIN'] != (origin if host==public_host else f'http://{host}'):
        return response(403,{'error':'Cross-origin requests are not allowed.'})
    if method in ('GET','HEAD'):
        if path=='/api/config':
            return response(200,{'hosted':True})
        files={'/':('index.html','text/html; charset=utf-8'),'/app.js':('app.js','text/javascript; charset=utf-8'),'/styles.css':('styles.css','text/css; charset=utf-8')}
        if path in files:
            name,kind=files[path]
            return response(200,(ROOT/'web'/name).read_bytes(),kind)
        return response(404,{'error':'Not found.'})
    if method!='POST':
        return response(405,{'error':'Method not allowed.'})
    length=int(env.get('CONTENT_LENGTH') or '0')
    if length<0 or length>MAX_BYTES:
        return response(413,{'error':'The upload limit is 20 MB.'})
    body=env['wsgi.input'].read(length)
    if len(body)!=length:
        raise ValueError('Incomplete upload. Please try again.')
    if path in ('/api/extract','/api/example'):
        if not _CONVERSIONS.acquire(blocking=False):
            return response(503,{'error':'Another statement is being processed. Please try again shortly.'})
        try:
            if path=='/api/example':
                from demo import example_pdf
                result=extract_pdf(example_pdf())
                result['warnings'].insert(0,{'row':None,'message':'Demonstration only: all transactions are invented.'})
            else:
                if not body.startswith(b'%PDF-'):
                    raise ValueError('Please select a valid PDF statement.')
                result=extract_pdf(body,env.get('HTTP_X_PDF_PASSWORD',''),ocr_bank=env.get('HTTP_X_OCR_BANK'),bank=env.get('HTTP_X_STATEMENT_BANK','auto'))
            return response(200,result)
        finally:
            _CONVERSIONS.release()
    data=json.loads(body)
    rows=data.get('transactions',[])
    if path=='/api/validate-ocr':
        from ocr_parser import _draft_result
        if not rows or len(rows)>20000:
            raise ValueError('Choose between 1 and 20,000 entries to validate.')
        if data.get('sort_by_date'):
            from datetime import datetime
            rows.sort(key=lambda r:datetime.strptime(r['date'],'%d/%m/%Y'))
        return response(200,_draft_result(rows,data.get('raw',[]),data.get('bank','Bank statement'),data.get('pages',0),[]))
    if path=='/api/export':
        kind=data.get('format','xml')
        if kind=='raw':
            return response(200,csv_bytes(data.get('raw',[]),RAW_FIELDS),'text/csv; charset=utf-8','raw-transactions.csv')
        if any('ocr_source' in r for r in rows):
            from ocr_parser import validate_ocr_rows
            errors=validate_ocr_rows(rows)
            if errors:
                raise ValueError('OCR export blocked. '+' '.join(errors[:5]))
            if data.get('ocr_reviewed') is not True:
                raise ValueError('Review all OCR entries against the PDF and confirm the review checkbox before exporting.')
        xml=tally_xml(rows,data.get('bank_ledger','Bank Account'),data.get('suspense_ledger','Suspense Account'))
        if kind=='xml':
            return response(200,xml,'application/xml; charset=utf-8','tally_bank_import.xml')
        if kind=='normalized':
            return response(200,csv_bytes(rows,NORMAL_FIELDS),'text/csv; charset=utf-8','normalized-transactions.csv')
        raise ValueError('Unknown export format.')
    return response(404,{'error':'Not found.'})


def application(environ,start_response):
    try:
        status,headers,body=route(environ)
    except ValueError as exc:
        status,headers,body=response(400,{'error':str(exc)})
    except (KeyError,TypeError,AttributeError):
        status,headers,body=response(400,{'error':'Invalid request data.'})
    except Exception:
        # Do not log statement text, passwords or exception payloads.
        status,headers,body=response(500,{'error':'Conversion failed. Check the PDF, password, bank, and extraction mode.'})
    start_response(f'{status} {HTTPStatus(status).phrase}',headers)
    return [] if environ['REQUEST_METHOD']=='HEAD' else [body]
