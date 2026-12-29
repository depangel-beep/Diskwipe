FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt gunicorn

COPY app.py s3_vault.py ./
COPY static/ ./static/

EXPOSE 80

CMD ["gunicorn", "-w", "2", "-b", "0.0.0.0:80", "app:app"]
