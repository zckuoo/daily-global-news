# 🌏 每日全球市場晨報（分析師實戰雲端版）

使用 **GitHub Actions + GitHub Pages + Gemini API**，每天台北時間早上 **08:00**（UTC `00:00`）由雲端自動抓取全球核心股・債・匯・商品報價與最新高權威財經新聞（不限 12 小時），翻譯整理成**股市資深分析師視角**的圖文並茂繁體中文網頁。

**電腦關機、睡覺或幾點開機都完全不影響！**

## ✨ 分析師升級版特色

- **核心定價錨補齊**：除美歐亞主要股市與外匯商品外，完整納入 **美債 10Y／5Y／30Y／3M 殖利率（以 bps 基點顯示變動）**、**VIX 恐慌指數（含波動區間標籤）**、**台積電 ADR**、**輝達 NVDA**、**S&P 500／那指 100 期貨** 與 **銅期貨（銅博士）**。
- **跨時區與休市標註**：每張報價卡標明**實際交易收盤日**與**休市沿用提醒**，並將圖表拆為 **「隔夜歐美盤＆關鍵風向球」** 與 **「前日亞太收盤」**，避免跨時區誤判。
- **30 秒極速版 & 半量化情緒儀表**：頂部直接顯示 Risk-On／Neutral／Risk-Off 市場定調、一句話開盤結論與 6 大核心 KPI；情緒分數由硬數據量化基準加上 AI 新聞修正（±15）透明合成。
- **跨市場聯動 & 台股開盤前瞻**：提供 **股・債・匯・商品聯動解讀**、**亞股與台股 09:00 開盤前瞻（含受惠／承壓族群）** 及 **未來 24–72 小時財經行事曆**。
- **不限 12 小時高權威新聞＋預期差標籤**：自動過濾噪音、優先加權一線財經媒體、跨區域去重，並標註 **優於預期／符合預期／低於預期／政策動向** 與受影響產業標籤。
- **歷史存檔 & 介面切換**：保留最近 90 天歷史存檔，支援深淺色主題、紅漲綠跌／綠漲紅跌切換、區域篩選與關鍵字搜尋。

---

## 🚀 5 分鐘啟用步驟

### 步驟 1：申請免費 Gemini API Key
1. 前往 [Google AI Studio](https://aistudio.google.com/apikey) 並登入 Google 帳號。
2. 點擊 **Create API key**，複製金鑰。

### 步驟 2：建立 GitHub Repository 並上傳檔案
1. 登入 GitHub，點擊右上角 **+** → **New repository**（建議選 **Public**）。
2. 上傳 `d:\DailyNews` 內的 `scripts/`、`templates/`、`docs/`、`requirements.txt`、`README.md`，並建立 `.github/workflows/daily_news.yml`。

### 步驟 3：設定 `GEMINI_API_KEY` 金鑰
1. 進入 **Settings → Secrets and variables → Actions → New repository secret**。
2. Name 輸入 `GEMINI_API_KEY`，Secret 貼上金鑰並儲存。

### 步驟 4：開啟 GitHub Pages 網址
1. 進入 **Settings → Pages**，Source 選 **Deploy from a branch**。
2. Branch 選 **`main`**、資料夾選 **`/docs`**，按 **Save**。

### 步驟 5：手動試跑第一次
1. 進入 **Actions → Daily Global Market News → Run workflow**。
2. 等待約 1 分鐘出現綠色勾勾 ✅ 後，打開 GitHub Pages 網址即可瀏覽！
