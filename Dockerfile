# MyTV in a container. Build it with:  docker build -t mytv .
FROM python:3.13-slim-trixie

# ffmpeg converts videos, tini cleans up after it.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg tini tzdata \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
# The ffmpeg from above is used, so the copy from pip is not needed.
RUN sed -i /imageio/d requirements.txt && pip install --no-cache-dir -r requirements.txt

COPY run.py ./
COPY mytv ./mytv
COPY web ./web

# Not as root. /data holds everything MyTV knows, /media is for films and shows.
RUN mkdir /data /media/films /media/shows && chown 1000:1000 /data
ENV MYTV_CONTAINER=1 MYTV_DATA=/data MYTV_FFMPEG=/usr/bin/ffmpeg HOME=/tmp PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
USER 1000:1000
VOLUME /data
EXPOSE 8787
STOPSIGNAL SIGTERM
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s \
  CMD ["python", "-c", "import urllib.request as u; u.build_opener(u.ProxyHandler({})).open('http://127.0.0.1:8787/api/ping', timeout=4)"]

ENTRYPOINT ["tini", "--", "python", "run.py"]
