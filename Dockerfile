FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY xauusd_app ./xauusd_app
ENV PYTHONUNBUFFERED=1
CMD ["sh", "-c", "uvicorn xauusd_app.main:app --host 0.0.0.0 --port ${PORT:-8080}"]
