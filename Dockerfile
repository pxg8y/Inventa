FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    INVENTA_DATA_DIR=/data \
    INVENTA_HOST=0.0.0.0 \
    INVENTA_PORT=4860

RUN groupadd -g 1000 inventa && \
    useradd -m -u 1000 -g 1000 inventa && \
    mkdir -p /app /data && \
    chown -R 1000:1000 /app /data

WORKDIR /app

COPY pyproject.toml README.md /app/
COPY src/ /app/src/

RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir .

USER 1000:1000

EXPOSE 4860

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:4860/api/v1/health', timeout=4).read()" || exit 1

CMD ["inventa", "serve", "--transport", "http", "--host", "0.0.0.0", "--port", "4860"]
