FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

# Dependências primeiro, para aproveitar o cache. Sem rembg.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py config.py ./
COPY services/ services/
COPY templates/ templates/
COPY static/ static/

RUN useradd --create-home appuser
USER appuser

# O Cloud Run define PORT. Um worker com threads economiza memória.
CMD exec gunicorn --bind 0.0.0.0:${PORT:-8080} --workers 1 --threads 8 --timeout 120 app:app
