FROM python:3.11-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg curl unzip gcc git \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

# Install Deno (auto JS runtime for yt-dlp fallback)
RUN curl -fsSL https://deno.land/install.sh | DENO_INSTALL=/usr/local sh

COPY . /app/
WORKDIR /app/
RUN apt-get update && apt-get install -y build-essential python3-dev && rm -rf /var/lib/apt/lists/*
RUN pip3 install --no-cache-dir -U -r requirements.txt

CMD bash start
