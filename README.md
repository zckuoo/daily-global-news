# 🌏 每日全球市場晨報（雲端自動版）

使用 **GitHub Actions + GitHub Pages + Gemini API**，每天台北時間早上 **08:00**（UTC `00:00`）由雲端自動收集過去 12 小時全球主要經濟體的最新市場消息與指數報價，翻譯整理成圖文並茂的繁體中文網頁。

**電腦關機、睡覺或幾點開機都完全不影響！**

## ✨ 功能特色

- 每天台北時間 `08:00` 自動執行，並保留歷史每日存檔（預設保留 90 天）。
- 涵蓋 **美國、中國與香港、歐洲與英國、日本、台灣、南韓、印度、大宗商品與外匯**。
- 內建 **Chart.js** 全球指數漲跌幅橫條圖、**SVG** 全球市場情緒儀表板、重點數據看板。
- 支援 **區域篩選、關鍵字搜尋、深淺色主題、紅漲綠跌／綠漲紅跌切換**。
- 支援手機與電腦響應式排版，早上打開網址就能直接閱讀。

---

## 🚀 5 分鐘啟用步驟（零程式基礎也能完成）

### 步驟 1：申請免費 Gemini API Key
1. 前往 [Google AI Studio](https://aistudio.google.com/apikey) 並登入 Google 帳號。
2. 點擊 **Create API key**，複製產生的金鑰（妥善保存，不要公開貼在網頁上）。

### 步驟 2：建立 GitHub Repository 並上傳檔案
1. 登入 GitHub，點擊右上角 **+** → **New repository**。
2. 輸入名稱（例如 `daily-global-news`），選擇 **Public**（免費帳號使用 GitHub Pages 建議選 Public），點擊 **Create repository**。
3. 在新 Repo 頁面點擊 **uploading an existing file**。
4. 把 `d:\DailyNews` 資料夾內的**所有檔案與資料夾**（包含 `.github`、`scripts`、`templates`、`docs`、`requirements.txt`、`README.md`）上傳並點擊 **Commit changes**。
   > 小提醒：`.github` 是隱藏資料夾，若網頁拖曳沒帶到 `.github/workflows/daily_news.yml`，可在 GitHub 網頁點 **Add file → Create new file**，檔名輸入 `.github/workflows/daily_news.yml` 並貼上內容即可。

### 步驟 3：設定 `GEMINI_API_KEY` 金鑰
1. 在 Repo 頁面進入 **Settings** → 左側 **Secrets and variables** → **Actions**。
2. 點擊 **New repository secret**。
3. Name 輸入：`GEMINI_API_KEY`
4. Secret 貼上你在步驟 1 複製的 Gemini API Key，點擊 **Add secret**。

### 步驟 4：開啟 GitHub Pages 網址
1. 進入 Repo 的 **Settings** → 左側 **Pages**。
2. 在 **Build and deployment → Source** 選擇 **Deploy from a branch**。
3. Branch 選擇 **`main`**、資料夾選擇 **`/docs`**，點擊 **Save**。
4. 稍等約 1 分鐘後，上方就會出現你的專屬晨報網址（例如 `https://你的帳號.github.io/daily-global-news/`）！

### 步驟 5：手動試跑第一次
1. 進入 Repo 的 **Actions** 分頁。
2. 點擊左側 **Daily Global Market News** → 右側 **Run workflow** → 綠色 **Run workflow** 按鈕。
3. 等待約 1 分鐘出現綠色勾勾 ✅ 後，重新整理你的 GitHub Pages 網址，就能看到第一份圖文並茂的繁體中文晨報！

---

## ⚙️ 常見調整
- **調整執行時間**：修改 `.github/workflows/daily_news.yml` 的 `cron: '0 0 * * *'`（GitHub 使用 UTC 時間，台北時間減 8 小時，例如台北 07:30 = `'30 23 * * *'`）。
- **切換 Gemini 模型**：可在 **Settings → Secrets and variables → Actions → Variables** 新增 `GEMINI_MODEL`，例如填入 `gemini-2.5-flash`。
- **關閉本機排程**：啟用雲端版後，記得回 Antigravity 的 **Automations** 儀表板把本機的「每日全球市場晨報」停用，避免重複執行。
