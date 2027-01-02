# The voice engine. Build from the top folder:  docker build -f deploy/Dockerfile -t mava .
FROM python:3.13-slim

WORKDIR /app
COPY requirements-live.txt .
RUN pip install --no-cache-dir -r requirements-live.txt
COPY src ./src
COPY examples ./examples

# Models, refunds, receipts and numbers live outside the image, in /data
ENV LIVE_HOST=0.0.0.0 LIVE_PORT=8100 LIVE_DATA=/data/live LIVE_MODELS=/data/models PYTHONUNBUFFERED=1
RUN useradd --uid 10001 mava && mkdir /data && chown mava /data
USER mava
VOLUME /data
EXPOSE 8100
HEALTHCHECK --start-period=90s --interval=30s CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8100/api/health', timeout=4)"]
CMD ["python", "-m", "src.live"]
