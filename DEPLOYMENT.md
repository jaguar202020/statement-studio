# Deploy Statement Studio

The Docker image includes the Python PDF parser, the OCR engine and its models,
and a Waitress WSGI server. No bank statements, exported CSV/XML files, local
dependencies, personal images or passwords belong in the repository or image.
The public demo is generated from invented transactions.

## Render

Create a Blueprint from this repository using `render.yaml`. It requests a free
Docker web service. The health check is `/health`, and `deploy.py` listens on
`0.0.0.0:$PORT`. Render supplies `RENDER_EXTERNAL_HOSTNAME` for hostname and
same-origin checks. For a custom domain, set `PUBLIC_ORIGIN` to its HTTPS origin.

Free instances sleep when idle. OCR is CPU/memory intensive: free-tier OCR
performance and memory availability need checking on the actual deployment.
One conversion runs at a time; additional requests receive a retry message.
Uploads remain limited to 20 MB, 200 text-PDF pages, or 12 OCR pages.

Uploads and conversion results are not retained by the application. On the
hosted site PDFs are transmitted to Render for processing; hosting-provider
infrastructure is outside the application's retention controls. HTTPS is
provided by Render. This release has no user accounts or saved statement history.

## Local hosted-mode check

```sh
pip install -r requirements-deploy.txt
python deploy.py
```

Open `http://127.0.0.1:10000`. For the existing local-only server use `python
server.py`. Run `python -m unittest -v test_webapp` for hosted API checks.

The synthetic tests work in GitHub Actions. Tests requiring private statements
skip when those fixtures are absent. Install `requirements-ocr.txt` to run real
OCR regression tests locally with your private fixtures.
