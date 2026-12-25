FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TRADINGDYOR_PIT_DB=/app/.tradingdyor/point_in_time.sqlite \
    TRADINGDYOR_PRODUCT_DB=/app/.tradingdyor/product.sqlite

WORKDIR /app
COPY pyproject.toml README.md ./
COPY tradingdyor ./tradingdyor
COPY web ./web
COPY scripts ./scripts

RUN python -m pip install --no-cache-dir .

EXPOSE 8000
CMD ["uvicorn", "tradingdyor.api:app", "--host", "0.0.0.0", "--port", "8000"]
