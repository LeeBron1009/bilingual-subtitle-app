"""字幕清理、斷句、時間碼檢查、本機翻譯、口語小抄。

翻譯用 Argos Translate（離線免費模型）。日文通常經英文中轉
（ja -> en -> zh），再用 OpenCC 轉成台灣繁體。品質定位是
「看得懂大意」，達不到 Muse 空間版的上下文重組等級，
README 有誠實說明。沒把握處標［待確認］。
"""
from __future__ import annotations

import re

# 片假名外來語常見還原表（可自行增補）。翻譯前先替換，避免原樣留在中文字幕。
KATAKANA_MAP = {
    "ブラボー": "Bravo",
    "ファイターズ": "鬥士隊",
    "エスコン": "Escon球場",
    "ありがとう": "謝謝",
    "すごい": "好厲害",
    "やばい": "不得了",
    "かわいい": "好可愛",
    "おいしい": "好吃",
    "がんばって": "加油",
    "がんばれ": "加油",
    "ファイト": "加油",
    "ナイス": "Nice",
    "グッド": "Good",
    "オッケー": "OK",
    "オーケー": "OK",
    "サンキュー": "Thank you",
    "バイバイ": "掰掰",
    "ハロー": "Hello",
    "ライブ": "現場演出",
    "コンサート": "演唱會",
    "アルバム": "專輯",
    "シングル": "單曲",
    "メンバー": "成員",
    "リーダー": "隊長",
    "ステージ": "舞台",
    "カメラ": "鏡頭",
    "コメント": "留言",
    "チャンネル": "頻道",
    "ファン": "粉絲",
    "アイドル": "偶像",
    "ダンス": "舞蹈",
    "ボーカル": "主唱",
    "ラップ": "饒舌",
    "サビ": "副歌",
    "イントロ": "前奏",
    "ホームラン": "全壘打",
    "ストライク": "好球",
    "ボール": "壞球",
    "アウト": "出局",
    "セーフ": "安全上壘",
    "ピッチャー": "投手",
    "バッター": "打者",
    "キャッチャー": "捕手",
    "スタジアム": "球場",
    "ドーム": "巨蛋",
    "チケット": "票",
    "グッズ": "周邊商品",
    "イベント": "活動",
    "ツアー": "巡迴",
    "デビュー": "出道",
    "カムバック": "回歸",
    "ミュージックビデオ": "MV",
    "バラエティ": "綜藝節目",
    "トーク": "訪談",
    "ゲーム": "遊戲",
    "チャレンジ": "挑戰",
    "ミッション": "任務",
    "チーム": "隊伍",
    "キャプテン": "隊長",
    "コーチ": "教練",
    "トレーニング": "訓練",
    "シーズン": "球季",
    "リーグ": "聯盟",
    "チャンピオン": "冠軍",
    "優勝": "優勝",
}

# 日文口語縮略／俚語小抄規則（原形與意思）
JA_CHEATSHEET = [
    ("じゃん", "じゃないか", "「不是…嗎」帶確認／吐槽語氣"),
    ("ちゃう", "てしまう", "「不小心就…了／做完了」"),
    ("じゃう", "でしまう", "「不小心就…了」"),
    ("なきゃ", "なければ", "「必須…／非…不可」"),
    ("なくちゃ", "なくては", "「必須…」"),
    ("てる", "ている", "「正在…／持續…」口語省略い"),
    ("てた", "ていた", "「當時正在…」"),
    ("とく", "ておく", "「先做好…」"),
    ("どく", "でおく", "「先做好…」"),
    ("って", "という／とは", "引用或話題標記，口語常見"),
    ("けど", "けれども", "「雖然…但是」句尾常省略後半"),
    ("からさ", "から", "「因為啊」帶說明語氣"),
    ("じゃあ", "では", "「那麼／那就」"),
    ("やっぱ", "やはり", "「果然／還是」"),
    ("めっちゃ", "とても", "「超級／非常」"),
    ("すげえ", "すごい", "「超厲害」粗俗口語"),
    ("やべえ", "やばい", "「不得了／糟了」粗俗口語"),
    ("うまい", "美味しい／上手い", "「好吃」或「很厲害」看上下文"),
    ("マジ", "本当に", "「真的假的／認真的」"),
    ("ガチ", "本気", "「認真的／真格的」"),
    ("なんか", "何か", "「總覺得／好像」填充詞"),
    ("ちょっと", "少し", "「稍微／等一下」也常作委婉拒絕"),
    ("なるほど", "なるほど", "「原來如此」"),
    ("確かに", "確かに", "「確實」"),
    ("そうそう", "そうそう", "「對對對」附和"),
    ("へえ", "へえ", "「欸～」驚訝／佩服"),
    ("えっと", "えっと", "「嗯…」思考填充詞"),
]

EN_CHEATSHEET = [
    ("gonna", "going to", "將要"),
    ("wanna", "want to", "想要"),
    ("gotta", "have got to", "必須"),
    ("kinda", "kind of", "有點"),
    ("yeah", "yes", "對／嗯"),
    ("nah", "no", "不"),
    ("stuff", "things", "東西／事情"),
    ("awesome", "great", "太棒了"),
    ("cool", "good / calm", "很酷／沒問題"),
    ("guys", "everyone", "大家"),
]

TAG_RE = re.compile(r"<[^>]+>")
KATAKANA_RE = re.compile(r"[ァ-ヶー]{2,}")


def clean_text(text: str) -> str:
    text = TAG_RE.sub("", text or "")
    text = text.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _parse_ts(ts: str) -> int:
    ts = ts.strip().replace(",", ".")
    parts = ts.split(":")
    if len(parts) == 3:
        h, m, s = parts
    else:
        h, m, s = "0", parts[0], parts[1]
    sec, _, ms = s.partition(".")
    return ((int(h) * 3600 + int(m) * 60 + int(sec)) * 1000
            + int((ms + "000")[:3]))


def parse_vtt(text: str) -> list[dict]:
    """解析 WebVTT（含 YouTube 滾動式自動字幕的原始 cue）。"""
    cues = []
    blocks = re.split(r"\n\s*\n", text.replace("\r\n", "\n"))
    for block in blocks:
        lines = [ln for ln in block.split("\n") if ln.strip() != ""]
        time_idx = None
        for i, ln in enumerate(lines):
            if "-->" in ln:
                time_idx = i
                break
        if time_idx is None:
            continue
        m = re.match(r"([\d:.]+)\s*-->\s*([\d:.]+)", lines[time_idx])
        if not m:
            continue
        start, end = _parse_ts(m.group(1)), _parse_ts(m.group(2))
        body_lines = [clean_text(ln) for ln in lines[time_idx + 1:]]
        body_lines = [ln for ln in body_lines if ln]
        if not body_lines or end <= start:
            continue
        cues.append({"startMs": start, "endMs": end, "lines": body_lines})
    cues.sort(key=lambda c: c["startMs"])
    return cues


# 日文助詞等不應出現在句首的字
JA_BAD_START = set("はがをにへとものでやかねよわさぞぜなぁ")


def clean_cues(raw: list[dict], lang: str = "") -> list[dict]:
    """清理滾動字幕、去重、重新斷句。

    YouTube 滾動式自動字幕每個 cue 常含上一句的尾巴＋新句，
    這裡只保留新出現的行，再把太碎的片段合併到看得完。
    """
    cleaned: list[dict] = []
    prev_lines: list[str] = []
    for cue in raw:
        lines = cue["lines"]
        # 去掉與前一個 cue 重複的行（滾動尾巴）
        new_lines = [ln for ln in lines if ln not in prev_lines]
        prev_lines = lines
        if not new_lines:
            continue
        text = " ".join(new_lines).strip()
        if not text:
            continue
        # 完全重複或被前句包含就跳過；前句被本句包含則延長前句
        if cleaned and text == cleaned[-1]["original"]:
            cleaned[-1]["endMs"] = max(cleaned[-1]["endMs"], cue["endMs"])
            continue
        cleaned.append({"startMs": cue["startMs"], "endMs": cue["endMs"],
                        "original": text})

    # 合併太碎／助詞開頭／けど・て形不拆：併入前一句
    merged: list[dict] = []
    for cue in cleaned:
        text = cue["original"]
        dur = (cue["endMs"] - cue["startMs"]) / 1000.0
        gap = (cue["startMs"] - merged[-1]["endMs"]) / 1000.0 if merged else 99
        too_fragment = dur < 1.1 and len(text) <= 10
        bad_start = lang.startswith("ja") and text and text[0] in JA_BAD_START
        prev_unfinished = bool(merged) and (
            merged[-1]["original"].endswith(("けど", "て", "で", "し", "から", "ので", "、", ","))
        )
        merged_dur = (cue["endMs"] - merged[-1]["startMs"]) / 1000.0 if merged else 0
        if (merged and gap < 0.9 and merged_dur <= 9.0
                and len(merged[-1]["original"]) + len(text) <= 70
                and (too_fragment or bad_start or prev_unfinished)):
            sep = "" if lang.startswith(("ja", "ko", "zh")) else " "
            merged[-1]["original"] = (merged[-1]["original"] + sep + text).strip()
            merged[-1]["endMs"] = cue["endMs"]
        else:
            merged.append(dict(cue))

    # 修正重疊與過短顯示時間（至少 0.8 秒，不超過下一句開始）
    for i, cue in enumerate(merged):
        nxt = merged[i + 1]["startMs"] if i + 1 < len(merged) else cue["endMs"] + 2000
        if cue["endMs"] > nxt:
            cue["endMs"] = max(cue["startMs"] + 400, nxt)
        if cue["endMs"] - cue["startMs"] < 800:
            cue["endMs"] = min(nxt, cue["startMs"] + 800)
    return [c for c in merged if c["endMs"] > c["startMs"] and c["original"]]


def timecode_anomalies(cues: list[dict], lang: str = "") -> dict:
    """檢查每句字數/秒速，找出被壓縮錯位的異常段。"""
    limit = 14.0 if lang.startswith(("ja", "ko", "zh")) else 30.0
    severe = 0
    for cue in cues:
        dur = max(0.1, (cue["endMs"] - cue["startMs"]) / 1000.0)
        cps = len(cue["original"]) / dur
        if cps > limit * 1.8 or (dur < 0.5 and len(cue["original"]) >= 12):
            severe += 1
    ratio = severe / len(cues) if cues else 0.0
    return {"severe": severe, "ratio": ratio, "suspicious": severe >= 2 or ratio > 0.15}


def apply_katakana_map(text: str) -> str:
    for jp, repl in sorted(KATAKANA_MAP.items(), key=lambda kv: -len(kv[0])):
        if jp in text:
            text = text.replace(jp, repl)
    return text


def make_cheatsheet(cues: list[dict], lang: str = "") -> list[dict]:
    rules = JA_CHEATSHEET if lang.startswith("ja") else EN_CHEATSHEET
    found, seen = [], set()
    joined = "\n".join(c["original"] for c in cues)
    for term, base, meaning in rules:
        if term in joined and term not in seen:
            seen.add(term)
            found.append({"term": term, "base": base, "meaning": meaning})
        if len(found) >= 12:
            break
    return found


class LocalTranslator:
    """離線翻譯：Argos Translate 的模型檔 + CTranslate2 + SentencePiece。

    不裝 argostranslate 本體（它會拉進 torch/stanza，很肥）；
    直接下載官方 .argosmodel（zip，內含 CT2 模型）到本機快取。
    路線：ja/ko -> en -> zh，再用 OpenCC 轉台灣繁體。
    品質是「看得懂大意」等級，達不到空間版上下文重組，README 有說明。
    模型下載失敗或語言不支援時回傳 None，呼叫端標［待確認］。
    """

    INDEX_URL = "https://raw.githubusercontent.com/argosopentech/argospm-index/main/index.json"
    UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) bilingual-subtitle-backend"

    def __init__(self, model_dir=None):
        import os
        self.model_dir = model_dir or os.environ.get(
            "TRANSLATE_MODEL_DIR",
            os.path.join(os.path.dirname(os.path.abspath(__file__)), "models"))
        self._engines = {}
        self._opencc = None
        self._tried_opencc = False
        self.available = None
        self.note = ""

    def _ensure(self):
        if self.available is not None:
            return self.available
        try:
            import ctranslate2  # noqa: F401
            import sentencepiece  # noqa: F401
            self.available = True
        except Exception as exc:
            self.available = False
            self.note = f"ctranslate2/sentencepiece 未安裝（{exc}），請先 pip install -r requirements.txt"
        return self.available

    def _model_path(self, from_code, to_code):
        """回傳已解壓的模型資料夾；沒有就下載（第一次用才下載，約 70-120MB/組）。"""
        import io, json, os, urllib.request, zipfile
        name = f"{from_code}_{to_code}"
        dest = os.path.join(self.model_dir, name)
        if os.path.isdir(os.path.join(dest, "model")):
            return dest
        os.makedirs(self.model_dir, exist_ok=True)
        req = urllib.request.Request(self.INDEX_URL, headers={"User-Agent": self.UA})
        index = json.loads(urllib.request.urlopen(req, timeout=30).read())
        link = None
        for pkg in index:
            if pkg.get("from_code") == from_code and pkg.get("to_code") == to_code:
                for cand in pkg.get("links", []):
                    if cand.startswith("https://"):
                        link = cand
                        break
            if link:
                break
        if not link:
            return None
        req = urllib.request.Request(link, headers={"User-Agent": self.UA})
        data = urllib.request.urlopen(req, timeout=300).read()
        tmp = os.path.join(self.model_dir, f".tmp-{name}")
        os.makedirs(tmp, exist_ok=True)
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            # 防 zip-slip：只解壓到 tmp 內
            for member in zf.namelist():
                target = os.path.normpath(os.path.join(tmp, member))
                if not target.startswith(os.path.normpath(tmp)):
                    raise ValueError("模型檔路徑異常")
            zf.extractall(tmp)
        # zip 內通常有一層資料夾（translate-ja_en-1_1/ 或 ja_en/）
        inner = [os.path.join(tmp, d) for d in os.listdir(tmp)
                 if os.path.isdir(os.path.join(tmp, d, "model"))]
        src_dir = inner[0] if inner else tmp
        if os.path.exists(dest):
            import shutil; shutil.rmtree(dest)
        os.replace(src_dir, dest)
        import shutil; shutil.rmtree(tmp, ignore_errors=True)
        return dest if os.path.isdir(os.path.join(dest, "model")) else None

    def _engine(self, from_code, to_code):
        key = (from_code, to_code)
        if key in self._engines:
            return self._engines[key]
        import os
        import ctranslate2
        import sentencepiece as spm
        path = self._model_path(from_code, to_code)
        if not path:
            self._engines[key] = None
            return None
        sp = spm.SentencePieceProcessor(model_file=os.path.join(path, "sentencepiece.model"))
        tr = ctranslate2.Translator(os.path.join(path, "model"),
                                     device="cpu", compute_type="int8")
        self._engines[key] = (sp, tr)
        return self._engines[key]

    def _translate_batch_once(self, texts, from_code, to_code):
        eng = self._engine(from_code, to_code)
        if not eng:
            return None
        sp, tr = eng
        tokenized = [sp.encode(t, out_type=str) for t in texts]
        results = tr.translate_batch(tokenized, beam_size=4, max_batch_size=32)
        out = []
        for r in results:
            text = sp.decode(r.hypotheses[0]) if r.hypotheses else ""
            text = text.replace("▁", " ").replace("⁇", "").strip()
            text = re.sub(r"\s+", " ", text)
            out.append(text)
        return out

    def _to_traditional(self, text):
        if not self._tried_opencc:
            self._tried_opencc = True
            try:
                from opencc import OpenCC
                self._opencc = OpenCC("s2twp")
            except Exception:
                self._opencc = None
        if self._opencc is not None:
            try:
                return self._opencc.convert(text)
            except Exception:
                return text
        return text

    def translate_many(self, texts, lang, keywords=None):
        """批次翻譯，回傳 list[str|None]（None=翻不了，呼叫端標待確認）。"""
        prepared = [apply_katakana_map((t or "").strip()) for t in texts]
        if lang.startswith("zh"):
            return [self._to_traditional(t) if t else "" for t in prepared]
        if not self._ensure():
            return [None] * len(texts)
        placeholders = {}
        protected = []
        for text in prepared:
            cur = text
            for i, kw in enumerate(keywords or []):
                kw = kw.strip()
                if kw and kw in cur:
                    token = f"ZZNAME{i}ZZ"
                    placeholders[token] = kw
                    cur = cur.replace(kw, token)
            protected.append(cur)
        src = (lang or "en").split("-")[0].lower()
        try:
            if src == "en":
                zh_list = self._translate_batch_once(protected, "en", "zh")
            elif src in ("ja", "ko", "es", "fr", "de", "pt", "it", "ru", "ar", "hi"):
                en_list = self._translate_batch_once(protected, src, "en")
                zh_list = (self._translate_batch_once(en_list, "en", "zh")
                           if en_list is not None else None)
            else:
                return [None] * len(texts)
        except Exception:
            return [None] * len(texts)
        if zh_list is None:
            return [None] * len(texts)
        out = []
        for zh in zh_list:
            if not zh:
                out.append(None)
                continue
            for token, kw in placeholders.items():
                zh = zh.replace(token, kw)
            zh = apply_katakana_map(zh)
            zh = self._to_traditional(zh)
            if KATAKANA_RE.search(zh):
                zh = KATAKANA_RE.sub("", zh).strip()
                zh = (zh + "［待確認］") if zh else "［待確認］"
            out.append(zh or None)
        return out

    def translate(self, text, lang, keywords=None):
        return self.translate_many([text], lang, keywords)[0]


def cues_to_srt(cues: list[dict]) -> str:
    def ts(ms: int) -> str:
        ms = max(0, int(ms))
        h, rem = divmod(ms, 3600000)
        m, rem = divmod(rem, 60000)
        s, milli = divmod(rem, 1000)
        return f"{h:02d}:{m:02d}:{s:02d},{milli:03d}"

    out = []
    for i, cue in enumerate(cues, 1):
        zh = cue.get("zh") or "［待確認］"
        original = cue.get("original") or ""
        out.append(f"{i}\n{ts(cue['startMs'])} --> {ts(cue['endMs'])}\n{zh}\n{original}\n")
    return "\n".join(out)
