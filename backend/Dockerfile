FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN python manage.py collectstatic --noinput || true
# Railway injects PORT; default 8000 for local/compose.
EXPOSE 8000
# Entrypoint migrates (idempotent) before serving, so a missing or
# misconfigured platform pre-deploy step can never leave the app
# serving 500s against an unmigrated DB. Cron services override the
# start command and never run the entrypoint. Local docker-compose
# overrides this command and migrates itself.
CMD ["sh", "entrypoint.sh"]
