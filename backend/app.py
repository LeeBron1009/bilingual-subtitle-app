#!/usr/bin/env python3
"""雙語字幕 App 自架後端（個人使用）。

啟動：
    SUBTITLE_APP_PASSWORD=你自己設的密碼 python app.py
沒設定密碼會拒絕啟動——這個後端能下載影片，絕不能裸奔公開。

API（除 /api/health 外都要 Authorization: Bearer <密碼>）：
    GET    /api/health
    POST   /api/jobs                 {url, keywords, quality}
    GET    /api/jobs/{id}            狀態/進度/失敗原因
    GET    /api/jobs/{id}/result     字幕 cues、口語小抄、媒體資訊（含簽名媒體網址）
    GET    /api/jobs/{id}/srt        雙語 SRT 下載
    GET    /api/jobs/{id}/media?token=...  串流音訊/畫面（支援 Range）
    POST   /api/jobs/{id}/retry
    DELETE /api/jobs/{id}

安全：密碼常數時間比對、CORS 只允許 GitHub Pages 與 localhost、
網址白名單（YouTube/Instagram/Facebook/X/Threads，TikTok 明確拒絕）、
同時處理數與建立頻率限流、媒體網址用 HMAC 簽名且會過期。
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import shutil
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pipeline import QUALITY_EST_MB_PER_MIN, PipelineError, process_job  # noqa: E402

PASSWORD = os.environ.get("SUBTITLE_APP_PASSWORD", "")
HOST = os.environ.get("SUBTITLE_HOST", "127.0.0.1")
PORT = int(os.environ.get("SUBTITLE_PORT") or os.environ.get("PORT", "8765"))
DATA_DIR = os.environ.get(
    "SUBTITLE_DATA_DIR",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "data"))
MAX_CONCURRENT = int(os.environ.get("SUBTITLE_MAX_CONCURRENT", "1"))
MAX_QUEUED = int(os.environ.get("SUBTITLE_MAX_QUEUED", "3"))
CREATE_PER_HOUR = int(os.environ.get("SUBTITLE_CREATE_PER_HOUR", "20"))
MEDIA_TOKEN_TTL = 6 * 3600

ALLOWED_HOSTS = {
    "youtube.com": "YouTube", "www.youtube.com": "YouTube",
    "m.youtube.com": "YouTube", "music.youtube.com": "YouTube",
    "youtu.be": "YouTube",
    "instagram.com": "Instagram", "www.instagram.com": "Instagram",
    "facebook.com": "Facebook", "www.facebook.com": "Facebook",
    "m.facebook.com": "Facebook", "fb.watch": "Facebook",
    "x.com": "X", "www.x.com": "X",
    "twitter.com": "X", "www.twitter.com": "X",
    "threads.net": "Threads", "www.threads.net": "Threads",
    "threads.com": "Threads", "www.threads.com": "Threads",
}
TIKTOK_HOSTS = {"tiktok.com", "www.tiktok.com", "vm.tiktok.com", "vt.tiktok.com"}
ALLOWED_ORIGINS = {"https://leebron1009.github.io"}
LOCAL_ORIGIN_RE = re.compile(r"^http://(localhost|127\.0\.0\.1)(:\d+)?$")

jobs: dict[str, dict] = {}
jobs_lock = threading.Lock()
run_semaphore = threading.Semaphore(MAX_CONCURRENT)
create_log: dict[str, list[float]] = {}


def job_dir(job_id: str) -> str:
    return os.path.join(DATA_DIR, "jobs", job_id)


def public_job(job: dict) -> dict:
    out = {k: job.get(k) for k in
           ("id", "status", "stage", "progressPct", "error", "sourceLabel",
            "quality", "createdAt", "title")}
    return out


def media_token(job_id: str) -> str:
    exp = int(time.time()) + MEDIA_TOKEN_TTL
    sig = hmac.new(PASSWORD.encode(), f"{job_id}.{exp}".encode(),
                   hashlib.sha256).hexdigest()[:32]
    return f"{exp}.{sig}"


def check_media_token(job_id: str, token: str) -> bool:
    try:
        exp_s, sig = token.split(".", 1)
        exp = int(exp_s)
    except Exception:
        return False
    if exp < time.time():
        return False
    expect = hmac.new(PASSWORD.encode(), f"{job_id}.{exp}".encode(),
                      hashlib.sha256).hexdigest()[:32]
    return hmac.compare_digest(sig, expect)


def validate_url(url: str) -> tuple[str, str]:
    """回傳 (正規化網址, 來源標籤)；不合規丟 PipelineError。"""
    if not isinstance(url, str) or len(url) > 2000:
        raise PipelineError("網址格式不正確，請貼完整的影片網址。")
    parsed = urlparse(url.strip())
    host = (parsed.hostname or "").lower()
    if host in TIKTOK_HOSTS or host.endswith(".tiktok.com"):
        raise PipelineError("不好意思，這個工具不支援 TikTok。請改貼 YouTube／Instagram／"
                            "Facebook／X／Threads 的公開影片，或把影片存下來用本機播放。")
    if parsed.scheme not in ("https", "http") or parsed.username or parsed.password:
        raise PipelineError("網址格式不正確，請貼 https 開頭的公開影片網址。")
    if host not in ALLOWED_HOSTS:
        raise PipelineError("只支援 YouTube、Instagram、Facebook、X、Threads 的公開影片網址，"
                            "其他網站不抓（避免被當跳板）。")
    label = ALLOWED_HOSTS[host]
    return url.strip(), label


def run_job(job_id: str):
    with jobs_lock:
        job = jobs.get(job_id)
        if not job:
            return
    acquired = run_semaphore.acquire(timeout=3600)
    if not acquired:
        with jobs_lock:
            job.update(status="failed", error="排隊逾時，請稍後重新處理。")
        return
    try:
        with jobs_lock:
            if job["status"] == "deleted":
                return
            job.update(status="processing", stage="準備中", progressPct=2, error=None)

        def progress(stage, pct):
            with jobs_lock:
                job.update(stage=stage, progressPct=pct)

        os.makedirs(job_dir(job_id), exist_ok=True)
        result = process_job(job, job_dir(job_id), progress)
        with jobs_lock:
            job.update(status="ready", stage="完成", progressPct=100,
                       title=result.get("title"))
    except PipelineError as exc:
        with jobs_lock:
            job.update(status="failed", error=str(exc), stage="失敗")
    except Exception as exc:  # 不把 stack trace 丟給前端
        with jobs_lock:
            job.update(status="failed", stage="失敗",
                       error=f"處理時發生未預期錯誤（{type(exc).__name__}），請重試；"
                             "一直失敗請看後端主控台訊息。")
        import traceback
        traceback.print_exc()
    finally:
        run_semaphore.release()


def load_existing_jobs():
    base = os.path.join(DATA_DIR, "jobs")
    if not os.path.isdir(base):
        return
    for job_id in os.listdir(base):
        result_path = os.path.join(base, job_id, "result.json")
        if not re.fullmatch(r"[a-f0-9]{32}", job_id):
            continue
        if os.path.exists(result_path):
            try:
                with open(result_path, encoding="utf-8") as fh:
                    result = json.load(fh)
                jobs[job_id] = {
                    "id": job_id, "status": "ready", "stage": "完成",
                    "progressPct": 100, "error": None,
                    "sourceLabel": result.get("sourceLabel"),
                    "quality": result.get("quality"),
                    "title": result.get("title"),
                    "createdAt": int(os.path.getmtime(result_path)),
                    "url": "", "keywords": [],
                }
            except Exception:
                continue


class Handler(BaseHTTPRequestHandler):
    server_version = "BilingualSubtitleBackend/1.0"
    protocol_version = "HTTP/1.1"

    # ---------- helpers ----------
    def log_message(self, fmt, *args):  # 不記錄密碼/網址細節到主控台以外
        sys.stderr.write("%s %s\n" % (self.command, self.path.split("?")[0]))

    def cors_origin(self):
        origin = self.headers.get("Origin", "")
        if origin in ALLOWED_ORIGINS or LOCAL_ORIGIN_RE.match(origin):
            return origin
        return None

    def send_cors(self):
        origin = self.cors_origin()
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Headers",
                             "Authorization, Content-Type, X-App-Password, Range")
            self.send_header("Access-Control-Allow-Methods",
                             "GET, POST, DELETE, OPTIONS")
            self.send_header("Access-Control-Expose-Headers",
                             "Content-Length, Content-Range, Accept-Ranges")

    def send_json(self, code: int, obj: dict):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_cors()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def authed(self) -> bool:
        auth = self.headers.get("Authorization", "")
        given = ""
        if auth.startswith("Bearer "):
            given = auth[7:]
        if not given:
            given = self.headers.get("X-App-Password", "")
        return bool(given) and hmac.compare_digest(given, PASSWORD)

    def require_auth(self) -> bool:
        if self.authed():
            return True
        self.send_json(401, {"error": "密碼不正確，或後端密碼已變更。請確認前端填的密碼"
                                      "與後端 SUBTITLE_APP_PASSWORD 一致。"})
        return False

    def read_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length > 64 * 1024:
            raise PipelineError("請求內容太大。")
        raw = self.rfile.read(length) if length else b"{}"
        return json.loads(raw.decode("utf-8"))

    # ---------- routes ----------
    def do_OPTIONS(self):
        self.send_response(204)
        self.send_cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        if path == "/api/health":
            self.send_json(200, {
                "ok": True, "service": "bilingual-subtitle-backend",
                "version": "1.0",
                "qualityEstimatesMbPerMin": QUALITY_EST_MB_PER_MIN,
                "note": "處理在你自己的後端跑；貼網址需要密碼。",
            })
            return
        m = re.fullmatch(r"/api/jobs/([a-f0-9]{32})(?:/(result|srt|media))?", path)
        if not m:
            self.send_json(404, {"error": "找不到這個路徑。"})
            return
        job_id, sub = m.group(1), m.group(2)
        if sub == "media":
            token = (parse_qs(parsed.query).get("token") or [""])[0]
            if not (check_media_token(job_id, token) or self.authed()):
                self.send_json(401, {"error": "媒體連結已過期，請回前端重新取得。"})
                return
            self.serve_media(job_id)
            return
        if not self.require_auth():
            return
        with jobs_lock:
            job = jobs.get(job_id)
            snapshot = dict(job) if job else None
        if not snapshot:
            self.send_json(404, {"error": "找不到這個工作，可能已被刪除。"})
            return
        if sub is None:
            self.send_json(200, public_job(snapshot))
        elif sub == "result":
            self.serve_result(job_id, snapshot)
        elif sub == "srt":
            self.serve_srt(job_id, snapshot)

    def do_POST(self):
        path = urlparse(self.path).path.rstrip("/") or "/"
        if path == "/api/jobs":
            if not self.require_auth():
                return
            self.create_job()
            return
        m = re.fullmatch(r"/api/jobs/([a-f0-9]{32})/retry", path)
        if m:
            if not self.require_auth():
                return
            self.retry_job(m.group(1))
            return
        self.send_json(404, {"error": "找不到這個路徑。"})

    def do_DELETE(self):
        path = urlparse(self.path).path.rstrip("/") or "/"
        m = re.fullmatch(r"/api/jobs/([a-f0-9]{32})", path)
        if not m:
            self.send_json(404, {"error": "找不到這個路徑。"})
            return
        if not self.require_auth():
            return
        job_id = m.group(1)
        with jobs_lock:
            job = jobs.get(job_id)
            if not job:
                self.send_json(404, {"error": "找不到這個工作，可能已被刪除。"})
                return
            if job["status"] in ("queued", "processing"):
                self.send_json(409, {"error": "處理中的工作不能刪除，等它完成或失敗後再刪。"})
                return
            jobs.pop(job_id, None)
        shutil.rmtree(job_dir(job_id), ignore_errors=True)
        self.send_json(200, {"ok": True, "deleted": job_id})

    # ---------- actions ----------
    def create_job(self):
        ip = self.client_address[0]
        now = time.time()
        with jobs_lock:
            recent = [t for t in create_log.get(ip, []) if now - t < 3600]
            if len(recent) >= CREATE_PER_HOUR:
                self.send_json(429, {"error": "建立工作的次數太頻繁，請等一會兒再試。"})
                return
            active = sum(1 for j in jobs.values()
                         if j["status"] in ("queued", "processing"))
            if active >= MAX_CONCURRENT + MAX_QUEUED:
                self.send_json(429, {"error": "後端忙碌中（同時處理與排隊已滿），"
                                              "請等目前的工作完成再送。"})
                return
            create_log[ip] = recent + [now]
        try:
            body = self.read_json()
            url, label = validate_url(body.get("url", ""))
            quality = str(body.get("quality") or "480")
            if quality not in ("audio", "360", "480", "720"):
                raise PipelineError("畫質只能選只要聲音／360p／480p／720p。")
            kw_raw = body.get("keywords") or ""
            if isinstance(kw_raw, list):
                keywords = [str(k).strip() for k in kw_raw if str(k).strip()][:20]
            else:
                keywords = [k.strip() for k in re.split(r"[,，、\s]+", str(kw_raw))
                            if k.strip()][:20]
        except PipelineError as exc:
            self.send_json(400, {"error": str(exc)})
            return
        except Exception:
            self.send_json(400, {"error": "請求格式不正確。"})
            return
        job_id = uuid.uuid4().hex
        job = {
            "id": job_id, "status": "queued", "stage": "排隊中", "progressPct": 0,
            "error": None, "sourceLabel": label, "quality": quality,
            "createdAt": int(now), "title": None,
            "url": url, "keywords": keywords,
        }
        with jobs_lock:
            jobs[job_id] = job
        threading.Thread(target=run_job, args=(job_id,), daemon=True).start()
        hint = ""
        if label == "Threads":
            hint = "Threads 常擋自動抓取；若失敗，請把影片存下來改用本機播放模式。"
        self.send_json(201, {**public_job(job), "hint": hint})

    def retry_job(self, job_id: str):
        with jobs_lock:
            job = jobs.get(job_id)
            if not job:
                self.send_json(404, {"error": "找不到這個工作，可能已被刪除。"})
                return
            if job["status"] in ("queued", "processing"):
                self.send_json(409, {"error": "這個工作還在處理中。"})
                return
            if not job.get("url"):
                self.send_json(400, {"error": "這個工作是後端重啟前留下的，沒有原始網址，"
                                              "請重新貼網址建立。"})
                return
            job.update(status="queued", stage="排隊中", progressPct=0, error=None)
        # 重新處理前先清舊檔，不要留孤兒檔
        shutil.rmtree(job_dir(job_id), ignore_errors=True)
        threading.Thread(target=run_job, args=(job_id,), daemon=True).start()
        self.send_json(200, public_job(job))

    def serve_result(self, job_id: str, job: dict):
        if job["status"] != "ready":
            self.send_json(409, {"error": "還沒處理完成。", **public_job(job)})
            return
        path = os.path.join(job_dir(job_id), "result.json")
        try:
            with open(path, encoding="utf-8") as fh:
                result = json.load(fh)
        except Exception:
            self.send_json(500, {"error": "結果檔遺失，請重新處理。"})
            return
        result = dict(result)
        result["mediaUrl"] = f"/api/jobs/{job_id}/media?token={media_token(job_id)}"
        result["srtUrl"] = f"/api/jobs/{job_id}/srt"
        self.send_json(200, result)

    def serve_srt(self, job_id: str, job: dict):
        path = os.path.join(job_dir(job_id), "subtitles.srt")
        if job["status"] != "ready" or not os.path.exists(path):
            self.send_json(409, {"error": "字幕還沒準備好。"})
            return
        with open(path, "rb") as fh:
            body = fh.read()
        self.send_response(200)
        self.send_cors()
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Disposition",
                         'attachment; filename="bilingual-subtitles.srt"')
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def serve_media(self, job_id: str):
        result_path = os.path.join(job_dir(job_id), "result.json")
        try:
            with open(result_path, encoding="utf-8") as fh:
                result = json.load(fh)
            media_file = os.path.basename(result["mediaFile"])
        except Exception:
            self.send_json(404, {"error": "媒體檔不存在，可能已被刪除。"})
            return
        path = os.path.join(job_dir(job_id), media_file)
        if not os.path.exists(path):
            self.send_json(404, {"error": "媒體檔不存在，可能已被刪除。"})
            return
        size = os.path.getsize(path)
        ctype = "audio/mp4" if media_file.endswith(".m4a") else "video/mp4"
        start, end = 0, size - 1
        range_header = self.headers.get("Range", "")
        m = re.match(r"bytes=(\d*)-(\d*)", range_header)
        partial = False
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                start = int(m.group(1))
                end = int(m.group(2)) if m.group(2) else size - 1
            else:
                start = max(0, size - int(m.group(2)))
            end = min(end, size - 1)
            if start > end:
                self.send_response(416)
                self.send_cors()
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            partial = True
        length = end - start + 1
        self.send_response(206 if partial else 200)
        self.send_cors()
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        if partial:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        with open(path, "rb") as fh:
            fh.seek(start)
            remaining = length
            while remaining > 0:
                chunk = fh.read(min(256 * 1024, remaining))
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    break
                remaining -= len(chunk)


def main():
    if not PASSWORD:
        sys.stderr.write(
            "拒絕啟動：沒有設定 SUBTITLE_APP_PASSWORD。\n"
            "這個後端能下載影片，必須設密碼。範例：\n"
            "  SUBTITLE_APP_PASSWORD=你自己設的密碼 python app.py\n")
        sys.exit(2)
    os.makedirs(os.path.join(DATA_DIR, "jobs"), exist_ok=True)
    load_existing_jobs()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"雙語字幕後端啟動：http://{HOST}:{PORT}（資料夾 {DATA_DIR}）")
    print("前端請填這個網址（經 Cloudflare Tunnel / Tailscale 變成 HTTPS 後填那個）。")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")


if __name__ == "__main__":
    main()
