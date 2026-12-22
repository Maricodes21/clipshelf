FROM node:22-bookworm-slim AS node
FROM python:3.12-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg ca-certificates && rm -rf /var/lib/apt/lists/*
COPY --from=node /usr/local/bin/node /usr/local/bin/node
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py spotify.py hosted.py ./
COPY static/ ./static/
RUN useradd --create-home --uid 10001 clipshelf
USER clipshelf
ENV PYTHONUNBUFFERED=1 CLIPSHELF_DATA=/tmp/clipshelf/data CLIPSHELF_DOWNLOADS=/tmp/clipshelf/downloads PORT=8765
EXPOSE 8765
CMD ["python", "hosted.py"]
