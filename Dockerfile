FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 TZ=Asia/Tashkent PIP_NO_CACHE_DIR=1 PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg fonts-noto-color-emoji git curl ca-certificates tzdata \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt && python -m playwright install --with-deps chromium
COPY . .
RUN mkdir -p /app/workspace /app/natijalar && useradd -m agent && chown -R agent /app
USER agent
ENV WORK_DIR=/app/workspace OUTPUT_DIR=/app/natijalar HOME=/home/agent
CMD ["python", "bot.py"]
