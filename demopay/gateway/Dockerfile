# SIMULATION ONLY - NO REAL FINANCIAL TRANSACTIONS
# Build context is the repo root so demopay/common is available.
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY demopay/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY demopay/__init__.py ./demopay/__init__.py
COPY demopay/common ./demopay/common
COPY demopay/gateway ./demopay/gateway
USER 10001
EXPOSE 8080
CMD ["uvicorn", "demopay.gateway.app:app", "--host", "0.0.0.0", "--port", "8080", "--workers", "1", "--no-access-log"]
