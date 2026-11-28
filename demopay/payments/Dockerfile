# SIMULATION ONLY - NO REAL FINANCIAL TRANSACTIONS
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY demopay/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY demopay/__init__.py ./demopay/__init__.py
COPY demopay/common ./demopay/common
COPY demopay/payments ./demopay/payments
USER 10001
EXPOSE 8002
CMD ["uvicorn", "demopay.payments.app:app", "--host", "0.0.0.0", "--port", "8002", "--workers", "1", "--no-access-log"]
