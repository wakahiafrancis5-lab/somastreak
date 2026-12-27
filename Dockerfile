FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
# LibreOffice turns PowerPoint and Word into PDF. The fonts stand in for Calibri, Cambria, Arial and Times.
RUN apt-get update && apt-get install -y --no-install-recommends \
        libreoffice-impress libreoffice-writer libreoffice-math \
        fonts-crosextra-carlito fonts-crosextra-caladea fonts-liberation fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt requirements-prod.txt ./
RUN pip install --no-cache-dir -r requirements-prod.txt
COPY . .
RUN DEBUG=0 SECRET_KEY=only-for-the-build python manage.py collectstatic --noinput \
    && useradd --create-home app && chown -R app /app
USER app
CMD ["sh", "-c", "python manage.py prepare_deploy && exec gunicorn config.wsgi --bind 0.0.0.0:${PORT:-8000} --workers 2 --threads 3 --timeout 120 --worker-tmp-dir /dev/shm --access-logfile -"]
