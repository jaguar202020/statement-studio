FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 APP_ENV=hosted
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 libgomp1 && rm -rf /var/lib/apt/lists/*
COPY requirements*.txt ./
RUN pip install --no-cache-dir -r requirements-deploy.txt
COPY bank_profiles.py converter.py statement_parser.py ocr_parser.py known_layout_ocr.py general_ocr.py webapp.py demo.py deploy.py ./
COPY web ./web
RUN useradd --create-home appuser
USER appuser
EXPOSE 10000
CMD ["python", "deploy.py"]
