# 雙語字幕播放器（公開網站版）

網站：https://leebron1009.github.io/bilingual-subtitle-app/

公開站本身不處理、不存任何影片。兩種模式：

## 1. 本機播放（影片＋SRT）

在瀏覽器選你自己的影片檔＋雙語 SRT（中文在上、原文在下，
例如從 Muse 空間版下載的 SRT），檔案只留在你的裝置裡，不上傳。
播放介面：雙語疊字、點句跳轉、高亮自動捲動、中文/原文開關、
上一句/重播/下一句、0.75/1/1.25 倍速、容器全螢幕（iPhone 改劇院模式）、
莫蘭迪六色主題。

## 2. 貼網址處理（自己的後端）

貼 YouTube／Instagram／Facebook／X／Threads 公開影片網址，
送到**你自己的後端**（`backend/`，跑在你電腦上）處理：
yt-dlp 抓原語自動字幕（日文優先）＋下載音訊/畫面、清理斷句、時間碼檢查、
沒有字幕時 faster-whisper 本機聽打、本機模型翻譯成台灣繁體中文，
完成後回這個頁面同一播放介面看，並可下載雙語 SRT。

- 後端安裝、Windows 一鍵啟動、HTTPS 通道（Tailscale Funnel 推薦 /
  Cloudflare Tunnel）說明都在 [`backend/README.md`](backend/README.md)。
- 後端密碼自己設（環境變數 `SUBTITLE_APP_PASSWORD`），前端填同一個，
  只存在你裝置的瀏覽器 localStorage，網站裡沒有任何預設密碼。
- 只抓公開影片，絕不登入你的社群帳號；Threads 常擋自動抓取，
  失敗請存下來用本機播放。不支援 TikTok。
- 翻譯是本機 Argos 模型（日文經英文中轉），品質為看得懂大意等級，
  不如 Muse 空間版的上下文重組；沒把握處標［待確認］。詳見 backend README。
- 處理速度依影片長度，聽打與翻譯都要時間，不是即時的，也不保證精準。

## 檔案

- `index.html`：前端（單檔，GitHub Pages 直接放）
- `backend/`：自架後端（Python，含 Dockerfile、Windows 啟動檔、說明）
- 本 repo 不含任何個人集數、影片、音訊、字幕或憑證；
  後端的 `.env`、`data/`、`models/` 已 gitignore，不要手動上傳。
