# The builder: Python, ffmpeg and the browser that checks pages. The web app runs elsewhere, such as on Vercel.
FROM python:3.13-slim-bookworm

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PLAYWRIGHT_BROWSERS_PATH=/browsers \
    HOST=0.0.0.0 PORT=8787 DATA_DIR=/data CHROMIUM_SANDBOX=0

WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg libgl1 libglib2.0-0 libatomic1 fonts-liberation fonts-noto-core tini \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.lock .
RUN pip install --no-cache-dir -r requirements.lock && playwright install --with-deps chromium-headless-shell \
    && rm -rf /var/lib/apt/lists/* && useradd --create-home app
COPY config config
COPY src src

EXPOSE 8787
# Saved builds go in /data, which hosts often mount as root. Everything else runs without root.
ENTRYPOINT ["tini", "--"]
CMD ["sh", "-c", "mkdir -p /data && chown app /data && exec setpriv --reuid=app --regid=app --init-groups env HOME=/home/app python -m src.server.app"]
