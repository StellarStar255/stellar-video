FROM node:22-slim AS build
WORKDIR /build
COPY package*.json ./
RUN npm ci
COPY ui.js rename-ui.js tracks.js sound.js sync.mjs view.txt ./
RUN npm run build
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates ffmpeg && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY server.py renames.py subtitles.py .
COPY static/index.html static/style.css static/THIRD-PARTY-NOTICES.txt ./static/
COPY --from=build /build/static/app.js ./static/
ENV MEDIA=/media STATE=/data
CMD ["python","-m","uvicorn","server:app","--host","0.0.0.0","--port","18770","--no-access-log"]
