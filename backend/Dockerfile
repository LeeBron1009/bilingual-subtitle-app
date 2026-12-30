FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py pipeline.py textproc.py ./
ENV SUBTITLE_HOST=0.0.0.0 SUBTITLE_PORT=8765 SUBTITLE_DATA_DIR=/data
VOLUME ["/data"]
EXPOSE 8765
# 密碼必須用環境變數注入（docker run -e SUBTITLE_APP_PASSWORD=...），沒設會拒絕啟動
CMD ["python", "app.py"]
