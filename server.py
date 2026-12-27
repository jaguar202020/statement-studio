"""Local-only web server. Financial documents are processed in memory."""
import argparse
import json
import logging
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from converter import extract_pdf, tally_xml, csv_bytes, NORMAL_FIELDS, RAW_FIELDS

ROOT = Path(__file__).resolve().parent
MAX_BYTES = 20 * 1024 * 1024


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass  # Do not log filenames, passwords, or statement contents.

    def send(self, status, body, content_type='application/json; charset=utf-8', filename=None):
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        if filename:
            self.send_header('Content-Disposition', f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(body)

    def error(self, status, message):
        self.send(status, json.dumps({'error': message}).encode())

    def allowed(self):
        host = self.headers.get('Host', '')
        if host not in (f'127.0.0.1:{self.server.server_port}', f'localhost:{self.server.server_port}'):
            self.error(403, 'Use the localhost address shown by the server.')
            return False
        origin = self.headers.get('Origin')
        if origin and origin != f'http://{host}':
            self.error(403, 'Cross-origin requests are not allowed.')
            return False
        return True

    def do_GET(self):
        if not self.allowed():
            return
        files = {'/': ('index.html', 'text/html; charset=utf-8'), '/app.js': ('app.js', 'text/javascript; charset=utf-8'), '/styles.css': ('styles.css', 'text/css; charset=utf-8')}
        entry = files.get(urlsplit(self.path).path)
        if not entry:
            return self.error(404, 'Not found.')
        self.send(200, (ROOT / 'web' / entry[0]).read_bytes(), entry[1])

    def do_POST(self):
        if not self.allowed():
            return
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if length < 0 or length > MAX_BYTES:
                return self.error(413, 'The upload limit is 20 MB.')
            self.connection.settimeout(60)
            body = self.rfile.read(length)
            path = urlsplit(self.path).path
            if path == '/api/extract':
                if not body.startswith(b'%PDF-'):
                    raise ValueError('Please select a valid PDF statement.')
                result = extract_pdf(body, self.headers.get('X-PDF-Password', ''), ocr_bank=self.headers.get('X-OCR-Bank'), bank=self.headers.get('X-Statement-Bank', 'auto'))
                self.send(200, json.dumps(result).encode())
            elif path == '/api/validate-ocr':
                from ocr_parser import _draft_result
                data = json.loads(body)
                rows = data.get('transactions', [])
                if not rows or len(rows) > 20000:
                    raise ValueError('Choose between 1 and 20,000 entries to validate.')
                if data.get('sort_by_date'):
                    from datetime import datetime
                    rows.sort(key=lambda row: datetime.strptime(row['date'], '%d/%m/%Y'))
                updated = _draft_result(rows, data.get('raw', []), data.get('bank', 'Bank statement'), data.get('pages', 0), [])
                self.send(200, json.dumps(updated).encode())
            elif path == '/api/example':
                from demo import example_pdf
                self.send(200, json.dumps(extract_pdf(example_pdf())).encode())
            elif path == '/api/export':
                data = json.loads(body)
                kind = data.get('format', 'xml')
                rows = data.get('transactions', [])
                if kind == 'raw':
                    self.send(200, csv_bytes(data.get('raw', []), RAW_FIELDS), 'text/csv; charset=utf-8', 'raw-transactions.csv')
                    return
                if any('ocr_source' in row for row in rows):
                    from ocr_parser import validate_ocr_rows
                    errors = validate_ocr_rows(rows)
                    if errors:
                        raise ValueError('OCR export blocked. ' + ' '.join(errors[:5]))
                    if data.get('ocr_reviewed') is not True:
                        raise ValueError('Review all OCR entries against the PDF and confirm the review checkbox before exporting.')
                # Validate every export with the same accounting rules.
                xml = tally_xml(rows, data.get('bank_ledger', 'Bank Account'), data.get('suspense_ledger', 'Suspense Account'))
                if kind == 'xml':
                    self.send(200, xml, 'application/xml; charset=utf-8', 'tally_bank_import.xml')
                elif kind == 'normalized':
                    self.send(200, csv_bytes(rows, NORMAL_FIELDS), 'text/csv; charset=utf-8', 'normalized-transactions.csv')
                else:
                    raise ValueError('Unknown export format.')
            else:
                self.error(404, 'Not found.')
        except (ValueError, KeyError, TypeError) as exc:
            self.error(400, str(exc))
        except Exception:
            logging.exception('Conversion failed')
            self.error(500, 'Conversion failed. Check that this is a text-based statement with recognizable transaction columns.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=8000)
    args = parser.parse_args()
    server = ThreadingHTTPServer(('127.0.0.1', args.port), Handler)
    print(f'Statement Studio is running at http://127.0.0.1:{args.port}', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.server_close()
