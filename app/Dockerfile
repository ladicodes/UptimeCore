FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py .

# Run as an unprivileged user; the container never needs root.
RUN useradd --create-home --uid 10001 appuser
USER appuser

EXPOSE 5000
# exec-form CMD so gunicorn is PID 1 and receives SIGTERM directly on `docker stop`.
CMD ["gunicorn", "--bind", "0.0.0.0:5000", "--workers", "2", "--graceful-timeout", "5", "--access-logfile", "-", "app:app"]
