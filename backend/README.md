# 雙語字幕 App 自架後端

讓 GitHub Pages 前端可以「貼網址處理」：處理跑在你自己的電腦（或你自己的伺服器），
GitHub 公開站本身不處理、不存你的影片。只供個人使用。

## 它做什麼

貼 YouTube／Instagram／Facebook／X／Threads 公開影片網址 →
yt-dlp 抓原語自動字幕（日文優先）＋下載音訊/畫面 →
清理滾動字幕、重新斷句、時間碼異常檢查 →
沒有字幕或時間碼異常時用 faster-whisper 本機聽打 →
本機模型翻譯成台灣繁體中文 → 前端同一播放介面看雙語字幕。

- 不支援 TikTok（貼到會禮貌拒絕）；只抓公開影片，絕不登入你的社群帳號。
- Threads 常擋自動抓取，失敗時請把影片存下來用前端的本機播放模式。
- 畫質：只要聲音／360p／480p（預設）／720p；480p 約 600kbps、音訊 96kbps AAC。
  估計大小（每分鐘）：只要聲音約 0.7 MB、360p 約 3.6 MB、480p 約 5.2 MB、720p 約 9.7 MB（估計值）。
- 處理成功自動清工作檔；刪工作時媒體、字幕一起清。

## 翻譯品質（誠實說明）

獨立後端沒有 Muse 的語言模型，翻譯用 **Argos Translate 離線模型**
（日文經英文中轉：ja → en → zh，再用 OpenCC 轉台灣繁體；模型第一次用時自動下載到
`backend/models/`，每組約 70–120 MB）。品質是「看得懂大意」等級：
省略主詞、倒裝、敬語距離、雙關常常翻不準，**達不到 Muse 空間版的上下文重組等級**。
片假名外來語有規則表輔助還原（例：ブラボー→Bravo），沒把握處標［待確認］。
想要高品質翻譯，請用 Muse 空間版處理後下載 SRT，再到公開站本機播放。

聽打模型優先 faster-whisper `large-v3-turbo`（CPU int8，第一次下載約 1.6 GB），
下載/載入失敗自動改 `small` 並在結果註明。電腦較慢可先設 `WHISPER_MODEL=small`。

## Windows 安裝與啟動（你的電腦）

1. 安裝 Python 3.11 以上：https://www.python.org/downloads/
   安裝時勾選 **Add python.exe to PATH**。
2. 安裝 ffmpeg（PowerShell 執行）：`winget install Gyan.FFmpeg`
   裝完關掉重開 PowerShell/命令提示字元，輸入 `ffmpeg -version` 確認。
3. 把整個 repo 下載下來，進 `backend` 資料夾，雙擊 **`start-windows.bat`**：
   第一次會自動建虛擬環境、安裝 `requirements.txt`（yt-dlp、faster-whisper 等免費套件），
   然後問你要設的後端密碼（自己想一個，前端要填同一個）。
4. 看到「雙語字幕後端啟動：http://127.0.0.1:8765」就是好了，視窗不要關（關了就停止）。
5. 第一次處理日文影片時會自動下載翻譯模型；第一次聽打會下載 whisper 模型，都需要網路與時間。

手動啟動（不用 bat）：

```powershell
cd backend
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
$env:SUBTITLE_APP_PASSWORD="你自己設的密碼"
.venv\Scripts\python app.py
```

沒設定 `SUBTITLE_APP_PASSWORD` 後端會拒絕啟動——它能下載影片，絕不能沒密碼公開。

## 讓 GitHub 前端連得到：HTTPS 通道（二選一）

GitHub Pages 是 HTTPS，瀏覽器不允許它連 `http://` 後端（同台電腦的 localhost 有時例外，
iPad/手機一定不行）。所以要把本機 `127.0.0.1:8765` 變成一個 HTTPS 網址。
**推薦 Tailscale Funnel**（網址固定、免費個人方案夠用）；缺點是要註冊 Tailscale 帳號、
電腦要開著。Cloudflare Tunnel 的快速模式免註冊，但每次重開網址都變、前端要重填。

### 方案 A：Tailscale Funnel（推薦，網址固定）

1. 電腦和手機/iPad 都裝 Tailscale，用同一個帳號登入（免費個人方案）。
2. 電腦啟動後端後，執行：`tailscale funnel 8765`
3. 它會給你一個固定的 `https://你的電腦名.你的tailnet.ts.net` 網址。
4. 到 GitHub 前端「貼網址處理」模式，填這個網址＋你設的密碼，存起來。
5. 注意：Funnel 是公開網址，靠後端密碼擋人——密碼請設長一點，不要分享。
   電腦關機或後端沒開時，前端會顯示連不上，屬正常。

### 方案 B：Cloudflare Tunnel 快速模式（免註冊，網址會變）

1. 安裝 cloudflared：`winget install Cloudflare.cloudflared`
2. 後端啟動後執行：`cloudflared tunnel --url http://127.0.0.1:8765`
3. 它會印一個 `https://xxxx.trycloudflare.com` 網址，填到前端。
4. 限制：每次重開 cloudflared 網址就換，要回前端改；官方定位是測試用途，
   不保證穩定/速度。想要固定網址需註冊 Cloudflare 並有自己的網域。

> 以上服務都沒有幫你註冊——帳號要你自己辦，辦好照上面指令跑即可。

## Docker（選用）

```bash
cd backend
cp .env.example .env   # 改成你自己的密碼，.env 不要上傳 GitHub
docker compose up -d --build
```

## 環境變數

| 變數 | 預設 | 說明 |
|---|---|---|
| `SUBTITLE_APP_PASSWORD` | （必填） | 後端密碼，沒設拒絕啟動 |
| `SUBTITLE_HOST` / `SUBTITLE_PORT` | `127.0.0.1` / `8765` | 監聽位置；不要直接綁 `0.0.0.0` 對外，用通道 |
| `SUBTITLE_DATA_DIR` | `backend/data` | 工作與媒體存放處 |
| `WHISPER_MODEL` | `large-v3-turbo` | 聽打模型，失敗自動改 small |
| `TRANSLATE_MODEL_DIR` | `backend/models` | Argos 翻譯模型快取 |
| `SUBTITLE_MAX_CONCURRENT` | `1` | 同時處理數（CPU 聽打很吃資源） |
| `SUBTITLE_CREATE_PER_HOUR` | `20` | 每來源每小時建立上限 |

## 安全設計

- 所有處理端點驗證密碼（Bearer / `X-App-Password`），常數時間比對。
- CORS 只允許 `https://leebron1009.github.io` 與 localhost 開發來源。
- 網址白名單只允許 YouTube/Instagram/Facebook/X/Threads 網域，TikTok 明確拒絕，
  其他網域拒絕（防被當 SSRF 跳板）；yt-dlp 不帶任何登入 cookie。
- 媒體串流網址用 HMAC 簽名、6 小時過期；密碼不寫進任何檔案（只用環境變數）。
- repo 是公開的：`.env`、`data/`、`models/` 都在 `.gitignore`，不要手動上傳它們。
