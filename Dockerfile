# Small official Python image
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Install dependencies first: this layer is cached until requirements.txt changes,
# so rebuilding after a code change is fast.
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

# Bake static files (admin CSS etc.) into the image; WhiteNoise serves them.
RUN DEBUG=0 SECRET_KEY=build-only python manage.py collectstatic --noinput

# Run as a non-root user
RUN useradd --create-home appuser
USER appuser

# Cloud Run tells us which port to listen on via $PORT (default 8080).
# 1 worker + threads suits Cloud Run's small instances; timeout 300s covers a batch of slow AI calls.
# JSON form + `exec` lets gunicorn receive stop signals directly; `sh -c` expands $PORT.
CMD ["sh", "-c", "exec gunicorn config.wsgi:application --bind 0.0.0.0:${PORT:-8080} --workers 1 --threads 8 --timeout 300"]
