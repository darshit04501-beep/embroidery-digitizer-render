FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 COOKIE_SECURE=1 HOME=/home/app DATA_DIR=/tmp/data
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 libgomp1 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 1000 app \
    && install -d -m 700 -o app -g app /tmp/data
WORKDIR /app
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY . .
USER 1000
EXPOSE 10000
CMD ["sh", "-ec", ": \"${SUPER_ADMIN_EMAIL:?Missing SUPER_ADMIN_EMAIL}\" \"${SUPER_ADMIN_PASSWORD:?Missing SUPER_ADMIN_PASSWORD}\" \"${APP_SECRET_KEY:?Missing APP_SECRET_KEY}\" \"${DATA_DIR:?Missing DATA_DIR}\"; exec uvicorn embroidery_app.api:app --host 0.0.0.0 --port \"${PORT:-10000}\" --workers 1"]
