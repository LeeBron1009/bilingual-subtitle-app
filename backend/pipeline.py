"""處理管線：yt-dlp 抓字幕/音訊/畫面 -> 清理斷句 -> 時間碼檢查
->（需要時）faster-whisper 聽打 -> 本機翻譯 -> 存結果，工作檔清理。

只抓公開影片，絕不帶任何帳號 cookie / 登入資訊給 yt-dlp。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys

from textproc import (LocalTranslator, clean_cues, cues_to_srt,
                      make_cheatsheet, parse_vtt, timecode_anomalies)

QUALITY_BITRATE = {"360": "400k", "480": "600k", "720": "1200k"}
QUALITY_EST_MB_PER_MIN = {"audio": 0.72, "360": 3.6, "480": 5.2, "720": 9.7}


class PipelineError(Exception):
    """給使用者看得懂的失敗原因。"""


def _yt_dlp_cmd() -> list[str]:
    exe = shutil.which("yt-dlp")
    if exe:
        return [exe]
    return [sys.executable, "-m", "yt_dlp"]


def _run(cmd: list[str], timeout: int, what: str) -> subprocess.CompletedProcess:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise PipelineError(f"{what}逾時，可能是網路太慢或影片太長，請重試或改上傳檔案。")
    except FileNotFoundError:
        raise PipelineError("找不到 yt-dlp，請先照 README 安裝後端相依套件。")
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip().splitlines()
        detail = tail[-1] if tail else ""
        raise PipelineError(friendly_ytdlp_error(detail, what))
    return proc


def friendly_ytdlp_error(detail: str, what: str) -> str:
    d = detail.lower()
    if "sign in" in d or "login" in d or "private" in d:
        return "這支影片需要登入或不是公開影片，後端只抓公開內容。請確認連結是公開的，或把影片存下來改用上傳／本機播放。"
    if "not available" in d or "removed" in d or "404" in d:
        return "影片不存在、已刪除或在這個地區無法觀看，請確認連結。"
    if "age" in d:
        return "這支影片有年齡限制，需要登入才能看，後端不登入帳號。請改用上傳／本機播放。"
    if "429" in d or "too many" in d or "rate" in d:
        return "來源網站暫時限流，請等幾分鐘再重試。"
    if "unsupported url" in d:
        return "這個連結格式不支援，請貼影片本人的網址（不是頻道或播放清單頁）。"
    if "ffmpeg" in d:
        return "找不到 ffmpeg，請照 README 安裝 ffmpeg 後重試。"
    return f"{what}失敗：{detail[:300] if detail else '未知錯誤'}。可重試，或改上傳檔案。"


def probe_info(url: str) -> dict:
    proc = _run(_yt_dlp_cmd() + [
        "--no-playlist", "--no-warnings", "--skip-download",
        "--dump-single-json", url,
    ], timeout=120, what="讀取影片資訊")
    try:
        return json.loads(proc.stdout)
    except Exception:
        raise PipelineError("讀不到影片資訊，請確認連結是公開影片。")


def pick_subtitle_lang(info: dict) -> tuple[str | None, str]:
    """回傳 (要抓的字幕語言碼, 來源說明)。原語優先，其次日文、英文。"""
    auto = info.get("automatic_captions") or {}
    manual = info.get("subtitles") or {}
    available = set(auto) | set(manual)
    if not available:
        return None, "無自動字幕"
    orig = (info.get("language") or "").lower()

    def find(prefix: str):
        cands = sorted([c for c in available
                        if c.lower() == prefix or c.lower().startswith(prefix + "-")],
                       key=len)
        # 避開翻譯軌（例如 ja-en 這種把日文翻成英文的軌）
        cands = [c for c in cands if c.lower().count("-") == 0
                 or c.lower().split("-")[0] == prefix and len(c) <= 5]
        return cands[0] if cands else None

    for prefix, label in [(orig, "原語字幕"), ("ja", "日文字幕"), ("en", "英文字幕"),
                          ("ko", "韓文字幕")]:
        if not prefix:
            continue
        hit = find(prefix.split("-")[0])
        if hit:
            kind = "手動字幕" if hit in manual and hit not in auto else "自動字幕"
            return hit, f"{label}（{kind} {hit}）"
    return None, "無可用字幕"


def download_subtitles(url: str, lang: str, work_dir: str) -> str | None:
    out_tpl = os.path.join(work_dir, "sub.%(ext)s")
    _run(_yt_dlp_cmd() + [
        "--no-playlist", "--no-warnings", "--skip-download",
        "--write-auto-subs", "--write-subs",
        "--sub-langs", lang, "--sub-format", "vtt/best",
        "-o", out_tpl, url,
    ], timeout=180, what="下載字幕")
    for name in sorted(os.listdir(work_dir)):
        if name.startswith("sub.") and name.endswith(".vtt"):
            return os.path.join(work_dir, name)
    return None


def download_media(url: str, quality: str, work_dir: str) -> str:
    """下載並轉檔成最終媒體檔，回傳檔案路徑（audio.m4a 或 video.mp4）。"""
    raw_tpl = os.path.join(work_dir, "raw.%(ext)s")
    if quality == "audio":
        fmt = "bestaudio[ext=m4a]/bestaudio/best"
    else:
        h = quality
        fmt = (f"bestvideo[height<={h}][ext=mp4]+bestaudio[ext=m4a]"
               f"/best[height<={h}][ext=mp4]/best[height<={h}]/best")
    _run(_yt_dlp_cmd() + [
        "--no-playlist", "--no-warnings", "-f", fmt,
        "--merge-output-format", "mp4", "-o", raw_tpl, url,
    ], timeout=1800, what="下載影片")
    raws = [os.path.join(work_dir, n) for n in os.listdir(work_dir)
            if n.startswith("raw.")]
    if not raws:
        raise PipelineError("下載完成但找不到影片檔，請重試。")
    raw = max(raws, key=os.path.getsize)

    if quality == "audio":
        final = os.path.join(work_dir, "audio.m4a")
        _run(["ffmpeg", "-y", "-i", raw, "-vn", "-c:a", "aac", "-b:a", "96k",
              "-movflags", "+faststart", final], timeout=900, what="音訊轉檔")
    else:
        final = os.path.join(work_dir, "video.mp4")
        bitrate = QUALITY_BITRATE[quality]
        _run(["ffmpeg", "-y", "-i", raw,
              "-vf", f"scale=-2:'min({quality},ih)'",
              "-c:v", "libx264", "-preset", "veryfast",
              "-b:v", bitrate, "-maxrate", bitrate,
              "-bufsize", str(int(bitrate[:-1]) * 2) + "k",
              "-c:a", "aac", "-b:a", "96k",
              "-movflags", "+faststart", final], timeout=1800, what="影片轉檔")
    if not os.path.exists(final) or os.path.getsize(final) == 0:
        raise PipelineError("轉檔後檔案是空的，請重試或換畫質。")
    return final


def extract_wav(media_path: str, work_dir: str) -> str:
    wav = os.path.join(work_dir, "audio16k.wav")
    _run(["ffmpeg", "-y", "-i", media_path, "-vn", "-ac", "1", "-ar", "16000", wav],
         timeout=600, what="抽取音訊")
    return wav


_WHISPER_CACHE: dict = {}


def transcribe(wav_path: str, prefer_lang: str = "") -> tuple[list[dict], str, str]:
    """faster-whisper 聽打。回傳 (cues, 語言, 使用模型說明)。

    模型優先 large-v3-turbo（env WHISPER_MODEL 可改），
    載入/下載失敗自動改 small 並在說明註明。
    """
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        raise PipelineError("faster-whisper 未安裝，請先 pip install -r requirements.txt。")
    wanted = os.environ.get("WHISPER_MODEL", "large-v3-turbo")
    candidates = [wanted] if wanted == "small" else [wanted, "small"]
    last_err = None
    model, used = None, ""
    for name in candidates:
        if name in _WHISPER_CACHE:
            model, used = _WHISPER_CACHE[name], name
            break
        try:
            model = WhisperModel(name, device="cpu", compute_type="int8")
            _WHISPER_CACHE[name] = model
            used = name
            break
        except Exception as exc:  # 下載被擋/網路問題 -> 備援
            last_err = exc
            continue
    if model is None:
        raise PipelineError(f"聽打模型載入失敗（{last_err}）。請檢查網路後重試，"
                            "或先用 WHISPER_MODEL=small 啟動後端。")
    note = f"faster-whisper {used}（CPU int8）"
    if used != wanted:
        note += f"；{wanted} 載入失敗，自動改用 {used} 備援"
    lang_arg = prefer_lang.split("-")[0] if prefer_lang else None
    # 自己用標準庫讀 16kHz mono PCM WAV 餵 numpy 陣列，
    # 避開 faster-whisper 內建 PyAV 解碼的版本相容問題。
    import wave as wave_mod
    import numpy as np
    with wave_mod.open(wav_path, "rb") as wf:
        frames = wf.readframes(wf.getnframes())
        channels = wf.getnchannels()
    audio = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
    if channels > 1:
        audio = audio.reshape(-1, channels).mean(axis=1)
    segments, info = model.transcribe(
        audio, language=lang_arg, beam_size=5, vad_filter=True)
    cues = []
    for seg in segments:
        text = re.sub(r"\s+", " ", seg.text or "").strip()
        if text:
            cues.append({"startMs": int(seg.start * 1000),
                         "endMs": int(seg.end * 1000), "original": text})
    return cues, (info.language or lang_arg or ""), note


def process_job(job: dict, job_dir: str, progress) -> dict:
    """跑完整管線。progress(stage, pct) 回報進度。回傳 result dict。"""
    url = job["url"]
    quality = job.get("quality") or "480"
    keywords = job.get("keywords") or []
    work_dir = os.path.join(job_dir, "work")
    os.makedirs(work_dir, exist_ok=True)
    warnings: list[str] = []
    try:
        progress("讀取影片資訊", 5)
        info = probe_info(url)
        title = info.get("title") or "未命名影片"
        duration = info.get("duration") or 0
        if duration and duration > 3 * 3600:
            raise PipelineError("影片超過 3 小時，處理會非常久，請改用較短的影片或分段上傳。")
        source_label = job.get("sourceLabel") or "影片"
        sub_lang, sub_label = pick_subtitle_lang(info)
        orig_lang = (info.get("language") or (sub_lang or "")).lower()

        cues: list[dict] = []
        cue_source = ""
        if sub_lang:
            progress(f"下載{sub_label}", 15)
            try:
                sub_path = download_subtitles(url, sub_lang, work_dir)
            except PipelineError as exc:
                sub_path = None
                warnings.append(f"字幕下載失敗（{exc}），改用聽打。")
            if sub_path:
                with open(sub_path, encoding="utf-8", errors="ignore") as fh:
                    raw = parse_vtt(fh.read())
                lang_for_clean = sub_lang.split("-")[0]
                cues = clean_cues(raw, lang_for_clean)
                orig_lang = orig_lang or lang_for_clean
                cue_source = sub_label
                check = timecode_anomalies(cues, lang_for_clean)
                if check["suspicious"]:
                    warnings.append(
                        f"自動字幕時間碼異常（{check['severe']} 句被壓縮錯位），"
                        "改用本機聽打核對實際語音時間。")
                    cues = []  # 走聽打路線，時間以語音為準
                    cue_source = ""

        progress("下載並轉檔媒體（畫質 "
                 + ("只要聲音" if quality == "audio" else quality + "p") + "）", 30)
        media_path = download_media(url, quality, work_dir)

        if not cues:
            progress("本機聽打中（依影片長度需要時間）", 55)
            wav = extract_wav(media_path, work_dir)
            cues, heard_lang, model_note = transcribe(wav, orig_lang)
            orig_lang = orig_lang or heard_lang
            cue_source = f"聽打（{model_note}）"
            if not cues:
                raise PipelineError("聽不到可辨識的語音，這支影片可能沒有人聲或音量太小。")
            cues = clean_cues(
                [{"startMs": c["startMs"], "endMs": c["endMs"],
                  "lines": [c["original"]]} for c in cues],
                (orig_lang or "").split("-")[0])

        progress("本機翻譯成台灣繁體中文", 80)
        translator = LocalTranslator()
        zh_list = translator.translate_many(
            [c["original"] for c in cues], orig_lang or "en", keywords)
        if all(z is None for z in zh_list):
            warnings.append("本機翻譯模型目前不可用（可能還沒下載成功或語言不支援），"
                            "中文欄先標［待確認］；檢查後端網路後重新處理。")
        for cue, zh in zip(cues, zh_list):
            cue["zh"] = zh if zh else "［待確認］"

        # 最終媒體搬到 job_dir，工作檔全清
        final_name = os.path.basename(media_path)
        final_path = os.path.join(job_dir, final_name)
        shutil.move(media_path, final_path)
        media_size = os.path.getsize(final_path)

        result = {
            "title": title,
            "sourceLabel": source_label,
            "cueSource": cue_source,
            "language": orig_lang,
            "durationSec": duration,
            "quality": quality,
            "mediaFile": final_name,
            "mediaBytes": media_size,
            "audioBytes": media_size if quality == "audio" else None,
            "videoBytes": media_size if quality != "audio" else None,
            "cues": cues,
            "cheatsheet": make_cheatsheet(cues, (orig_lang or "").split("-")[0]),
            "warnings": warnings,
            "translationNote": "本機 Argos 模型翻譯（日文經英文中轉），品質為看得懂大意等級，"
                               "不如 Muse 空間版的上下文重組；沒把握處標［待確認］。",
        }
        with open(os.path.join(job_dir, "result.json"), "w", encoding="utf-8") as fh:
            json.dump(result, fh, ensure_ascii=False)
        with open(os.path.join(job_dir, "subtitles.srt"), "w", encoding="utf-8") as fh:
            fh.write(cues_to_srt(cues))
        progress("完成", 100)
        return result
    finally:
        # 處理成功或失敗都清工作資料夾，不累積殘留
        shutil.rmtree(work_dir, ignore_errors=True)
