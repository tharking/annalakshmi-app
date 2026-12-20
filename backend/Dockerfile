FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN python manage.py collectstatic --noinput || true
# Railway injects PORT; default 8000 for local/compose.
EXPOSE 8000
# Migrations run as the Railway pre-deploy (release) command, not here,
# so cron services reusing this image never race migrations. Local
# docker-compose overrides this command and migrates itself.
CMD ["sh", "-c", "gunicorn config.wsgi:application --bind 0.0.0.0:${PORT:-8000} --workers ${WEB_CONCURRENCY:-2} --timeout 120"]
