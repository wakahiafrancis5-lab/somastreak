FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY requirements.txt requirements-prod.txt ./
RUN pip install --no-cache-dir -r requirements-prod.txt
COPY . .
RUN DEBUG=0 SECRET_KEY=only-for-the-build python manage.py collectstatic --noinput \
    && useradd --create-home app && chown -R app /app
USER app
CMD ["sh", "-c", "python manage.py prepare_deploy && exec gunicorn config.wsgi --bind 0.0.0.0:${PORT:-8000} --workers 2 --threads 3 --timeout 120 --worker-tmp-dir /dev/shm --access-logfile -"]
