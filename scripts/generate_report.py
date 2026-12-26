#!/usr/bin/env python3
"""
每日全球市場晨報產生器（股市資深分析師升級版）
特色：
1. 核心定價錨：美股四大指數、TSM ADR / NVDA、美股期貨、美國公債殖利率（bps 變動）、
   VIX 恐慌指數、歐亞主要股市、外匯與大宗商品（含銅期貨），並標註精確收盤日與休市狀態。
2. 新聞不限 12 小時：廣泛收集全球主要經濟體最新高權威財經新聞，依來源權威度與時效排序，
   並進行跨區域去重與噪音過濾。
3. 半量化市場情緒分數：以 VIX、美債殖利率、美歐亞股市寬度算出客觀基準分，
   再結合 Gemini AI 進行 ±15 分新聞面修正並揭露計分依據。
4. 實戰交易結構：30 秒重點速覽（Risk-On / Risk-Off）、股債匯跨市場聯動解讀、
   亞股與台股 09:00 開盤前瞻、新聞預期差（優於／符合／低於預期）與受影響產業標籤、
   以及未來 24–72 小時財經行事曆。
"""

from __future__ import annotations

import email.utils
import html
import json
import os
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus

import feedparser
import requests
import yfinance as yf
from bs4 import BeautifulSoup
from jinja2 import Environment, FileSystemLoader, select_autoescape

# ---------- 基本設定 ----------
ROOT_DIR = Path(__file__).resolve().parent.parent
TEMPLATE_DIR = ROOT_DIR / "templates"
DOCS_DIR = ROOT_DIR / "docs"
REPORTS_DIR = DOCS_DIR / "reports"
ARCHIVE_PATH = REPORTS_DIR / "archive.json"

TAIPEI_TZ = timezone(timedelta(hours=8))
NOW_UTC = datetime.now(timezone.utc)
NOW_TW = NOW_UTC.astimezone(TAIPEI_TZ)

REPORT_DATE = NOW_TW.strftime("%Y-%m-%d")
MAX_ARCHIVE_DAYS = 90

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/128.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8",
}

# ---------- 全球市場核心定價指標清單 ----------
# quote_type:
#   "index" / "equity" / "fx" / "commodity" -> 顯示漲跌幅 (%)
#   "yield" -> 殖利率以 % 顯示，變動以 bps (基點) 顯示
#   "vix"   -> 恐慌指數，同時標註波動區間狀態
MARKET_GROUPS: list[dict[str, Any]] = [
    {
        "id": "us_core",
        "group": "🇺🇸 隔夜美股與關鍵風向球",
        "session_tag": "隔夜美盤",
        "quotes": [
            {"symbol": "^GSPC", "name": "S&P 500", "region": "美國", "flag": "🇺🇸", "quote_type": "index"},
            {"symbol": "^IXIC", "name": "那斯達克", "region": "美國", "flag": "🇺🇸", "quote_type": "index"},
            {"symbol": "^DJI", "name": "道瓊工業", "region": "美國", "flag": "🇺🇸", "quote_type": "index"},
            {"symbol": "^SOX", "name": "費城半導體", "region": "美國", "flag": "🇺🇸", "quote_type": "index"},
            {"symbol": "TSM", "name": "台積電 ADR", "region": "台股風向", "flag": "🇹🇼", "quote_type": "equity"},
            {"symbol": "NVDA", "name": "輝達 NVDA", "region": "AI 指標", "flag": "🤖", "quote_type": "equity"},
            {"symbol": "ES=F", "name": "S&P 500 期貨", "region": "盤後/期貨", "flag": "🇺🇸", "quote_type": "index"},
            {"symbol": "NQ=F", "name": "那指 100 期貨", "region": "盤後/期貨", "flag": "🇺🇸", "quote_type": "index"},
        ],
    },
    {
        "id": "rates_vol",
        "group": "🏦 美債殖利率與波動率定價錨",
        "session_tag": "債市與恐慌",
        "quotes": [
            {"symbol": "^TNX", "name": "美債 10 年期", "region": "核心利率", "flag": "🇺🇸", "quote_type": "yield"},
            {"symbol": "^FVX", "name": "美債 5 年期", "region": "中期利率", "flag": "🇺🇸", "quote_type": "yield"},
            {"symbol": "^TYX", "name": "美債 30 年期", "region": "長天期", "flag": "🇺🇸", "quote_type": "yield"},
            {"symbol": "^IRX", "name": "美債 3 個月", "region": "短天期", "flag": "🇺🇸", "quote_type": "yield"},
            {"symbol": "^VIX", "name": "VIX 恐慌指數", "region": "市場波動", "flag": "⚡", "quote_type": "vix"},
        ],
    },
    {
        "id": "eu_indices",
        "group": "🇪🇺 隔夜歐洲主要指數",
        "session_tag": "隔夜歐盤",
        "quotes": [
            {"symbol": "^GDAXI", "name": "德國 DAX", "region": "德國", "flag": "🇩🇪", "quote_type": "index"},
            {"symbol": "^FTSE", "name": "英國富時 100", "region": "英國", "flag": "🇬🇧", "quote_type": "index"},
            {"symbol": "^FCHI", "name": "法國 CAC 40", "region": "法國", "flag": "🇫🇷", "quote_type": "index"},
            {"symbol": "^STOXX50E", "name": "歐洲斯托克 50", "region": "歐元區", "flag": "🇪🇺", "quote_type": "index"},
        ],
    },
    {
        "id": "asia_indices",
        "group": "🌏 前日亞太主要指數（註：昨日收盤）",
        "session_tag": "前日亞盤",
        "quotes": [
            {"symbol": "^TWII", "name": "台灣加權", "region": "台灣", "flag": "🇹🇼", "quote_type": "index"},
            {"symbol": "^N225", "name": "日經 225", "region": "日本", "flag": "🇯🇵", "quote_type": "index"},
            {"symbol": "000001.SS", "name": "上證指數", "region": "中國", "flag": "🇨🇳", "quote_type": "index"},
            {"symbol": "^HSI", "name": "香港恒生", "region": "香港", "flag": "🇭🇰", "quote_type": "index"},
            {"symbol": "^KS11", "name": "韓國 KOSPI", "region": "南韓", "flag": "🇰🇷", "quote_type": "index"},
            {"symbol": "^BSESN", "name": "印度 Sensex", "region": "印度", "flag": "🇮🇳", "quote_type": "index"},
        ],
    },
    {
        "id": "fx_commodities",
        "group": "💱 外匯・大宗商品・加密貨幣",
        "session_tag": "跨資產",
        "quotes": [
            {"symbol": "DX-Y.NYB", "name": "美元指數 DXY", "region": "外匯", "flag": "💵", "quote_type": "fx"},
            {"symbol": "TWD=X", "name": "美元/台幣", "region": "外匯", "flag": "🇹🇼", "quote_type": "fx"},
            {"symbol": "JPY=X", "name": "美元/日圓", "region": "外匯", "flag": "🇯🇵", "quote_type": "fx"},
            {"symbol": "EURUSD=X", "name": "歐元/美元", "region": "外匯", "flag": "🇪🇺", "quote_type": "fx"},
            {"symbol": "GC=F", "name": "黃金期貨", "region": "避險商品", "flag": "🥇", "quote_type": "commodity"},
            {"symbol": "CL=F", "name": "WTI 原油", "region": "能源", "flag": "🛢️", "quote_type": "commodity"},
            {"symbol": "HG=F", "name": "銅期貨（銅博士）", "region": "景氣風向", "flag": "🧱", "quote_type": "commodity"},
            {"symbol": "BTC-USD", "name": "比特幣", "region": "加密資產", "flag": "₿", "quote_type": "commodity"},
        ],
    },
]

# ---------- 權威媒體加權與噪音過濾 ----------
TIER1_SOURCES = (
    "reuters", "bloomberg", "wall street journal", "wsj", "financial times", "ft.com",
    "cnbc", "marketwatch", "barron", "bbc", "nikkei", "associated press", "ap news",
    "economic times", "south china morning post", "scmp",
    "經濟日報", "工商時報", "鉅亨", "cnyes", "中央社", "cna", "財訊", "自由財經",
    "聯合報", "moneyudn", "今周刊", "yahoo", "investing.com",
)

NOISE_KEYWORDS = (
    "podcast", "watch live", "live updates blog", "horoscope", "lottery",
    "sponsored", "promoted", "promo code", "coupon", "買一送一", "優惠碼", "抽獎",
)


def _gnews_rss(
    query: str,
    hl: str = "en-US",
    gl: str = "US",
    ceid: str = "US:en",
    window: str = "3d",
) -> str:
    q = f"{query} when:{window}" if window else query
    return (
        f"https://news.google.com/rss/search?"
        f"q={quote_plus(q)}&hl={hl}&gl={gl}&ceid={ceid}"
    )


# ---------- 各國 RSS 新聞來源（不限 12 小時，涵蓋最新 3 日高重要性焦點） ----------
REGION_FEEDS: list[dict[str, Any]] = [
    {
        "id": "us",
        "name": "美國",
        "flag": "🇺🇸",
        "feeds": [
            "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=100003114",
            "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=15839135",
            "https://feeds.content.dowjones.io/public/rss/mw_topstories",
            _gnews_rss("US stock market Fed Treasury yields earnings Wall Street", window="3d"),
        ],
    },
    {
        "id": "cn",
        "name": "中國與香港",
        "flag": "🇨🇳",
        "feeds": [
            _gnews_rss("中國 經濟 股市 央行 政策 刺激", hl="zh-TW", gl="TW", ceid="TW:zh-Hant", window="3d"),
            _gnews_rss("China economy PBOC stimulus stock market Hong Kong Hang Seng", window="3d"),
        ],
    },
    {
        "id": "eu",
        "name": "歐洲與英國",
        "flag": "🇪🇺",
        "feeds": [
            "https://feeds.bbci.co.uk/news/business/rss.xml",
            _gnews_rss("Europe ECB UK Bank of England DAX FTSE inflation economy markets", window="3d"),
        ],
    },
    {
        "id": "jp",
        "name": "日本",
        "flag": "🇯🇵",
        "feeds": [
            _gnews_rss("日本 股市 日經 日本央行 日圓 升息", hl="zh-TW", gl="TW", ceid="TW:zh-Hant", window="3d"),
            _gnews_rss("Japan Nikkei Bank of Japan yen inflation bond yield market", window="3d"),
        ],
    },
    {
        "id": "tw",
        "name": "台灣",
        "flag": "🇹🇼",
        "feeds": [
            _gnews_rss("台股 台積電 外資 台灣 經濟 央行", hl="zh-TW", gl="TW", ceid="TW:zh-Hant", window="3d"),
            _gnews_rss("台灣 半導體 AI伺服器 法人 匯率 財經", hl="zh-TW", gl="TW", ceid="TW:zh-Hant", window="3d"),
        ],
    },
    {
        "id": "kr",
        "name": "南韓",
        "flag": "🇰🇷",
        "feeds": [
            _gnews_rss("South Korea KOSPI Samsung SK Hynix Bank of Korea won economy", window="3d"),
            _gnews_rss("韓國 股市 三星 海力士 央行 經濟", hl="zh-TW", gl="TW", ceid="TW:zh-Hant", window="3d"),
        ],
    },
    {
        "id": "in",
        "name": "印度",
        "flag": "🇮🇳",
        "feeds": [
            "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms",
            _gnews_rss("India Sensex Nifty RBI rupee economy stock market", window="3d"),
        ],
    },
    {
        "id": "commodities",
        "name": "大宗商品與匯率",
        "flag": "🌐",
        "feeds": [
            _gnews_rss("crude oil OPEC gold price copper US dollar Treasury yield bitcoin", window="3d"),
            _gnews_rss("黃金 原油 美債殖利率 美元 銅價 比特幣", hl="zh-TW", gl="TW", ceid="TW:zh-Hant", window="3d"),
        ],
    },
]

# 未來 24–72 小時財經行事曆／事件素材來源
CALENDAR_FEEDS: list[str] = [
    _gnews_rss("economic calendar this week CPI PCE jobs report FOMC Fed earnings", window="3d"),
    _gnews_rss("本週 財經 行事曆 總經 數據 聯準會 財報 公布", hl="zh-TW", gl="TW", ceid="TW:zh-Hant", window="3d"),
]


def clean_html(raw: str, max_len: int = 240) -> str:
    if not raw:
        return ""
    text = BeautifulSoup(html.unescape(raw), "html.parser").get_text(" ", strip=True)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > max_len:
        text = text[: max_len - 1].rstrip() + "…"
    return text


def parse_entry_time(entry: Any) -> datetime | None:
    for attr in ("published_parsed", "updated_parsed"):
        parsed = getattr(entry, attr, None)
        if parsed:
            try:
                return datetime.fromtimestamp(time.mktime(parsed), tz=timezone.utc)
            except (OverflowError, ValueError):
                pass
    for attr in ("published", "updated"):
        raw = getattr(entry, attr, None)
        if raw:
            try:
                dt = email.utils.parsedate_to_datetime(raw)
                return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
            except (TypeError, ValueError):
                pass
    return None


def is_tier1_source(source: str, url: str) -> bool:
    hay = f"{source} {url}".lower()
    return any(tok in hay for tok in TIER1_SOURCES)


def is_noise(title: str) -> bool:
    low = title.lower()
    return any(kw in low for kw in NOISE_KEYWORDS)


def vix_regime(vix_val: float) -> str:
    if vix_val < 14:
        return "極低波動"
    if vix_val < 18:
        return "低波動平穩"
    if vix_val < 22:
        return "中性戒備"
    if vix_val < 28:
        return "高波動警戒"
    return "顯著恐慌"


def build_sparkline(
    closes: list[float],
    quote_type: str = "index",
    width: int = 160,
    height: int = 36,
) -> dict[str, Any] | None:
    """將最近約 20 個交易日收盤價轉成輕量內嵌 SVG 迷你趨勢線（含漸層面積與區間漲跌）。"""
    pts = [float(v) for v in closes[-20:] if v is not None]
    if len(pts) < 2:
        return None

    pad_x = 3.0
    pad_y = 4.0
    usable_w = width - pad_x * 2
    usable_h = height - pad_y * 2

    min_v = min(pts)
    max_v = max(pts)
    span = max_v - min_v

    coords: list[tuple[float, float]] = []
    n = len(pts)
    for i, val in enumerate(pts):
        x = pad_x + (usable_w * i / (n - 1))
        if span == 0:
            y = height / 2.0
        else:
            y = pad_y + usable_h * (1.0 - (val - min_v) / span)
        coords.append((round(x, 1), round(y, 1)))

    line_points = " ".join(f"{x},{y}" for x, y in coords)
    first_x = coords[0][0]
    last_x, last_y = coords[-1]
    base_y = round(height - 1.0, 1)
    area_points = f"{first_x},{base_y} {line_points} {last_x},{base_y}"

    first_v, last_v = pts[0], pts[-1]
    diff = last_v - first_v
    if quote_type == "yield":
        bps = diff * 100.0
        if bps > 0.05:
            trend_dir = "up"
            period_label = f"+{bps:.1f} bps"
        elif bps < -0.05:
            trend_dir = "down"
            period_label = f"{bps:.1f} bps"
        else:
            trend_dir = "flat"
            period_label = "0.0 bps"
    else:
        pct = ((last_v - first_v) / first_v) * 100.0 if first_v else 0.0
        if pct > 0.05:
            trend_dir = "up"
            period_label = f"+{pct:.1f}%"
        elif pct < -0.05:
            trend_dir = "down"
            period_label = f"{pct:.1f}%"
        else:
            trend_dir = "flat"
            period_label = "0.0%"

    return {
        "points": line_points,
        "area_points": area_points,
        "last_x": last_x,
        "last_y": last_y,
        "trend_dir": trend_dir,
        "period_label": period_label,
        "days": n,
    }


def fetch_market_quotes() -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """抓取全球主要指數、債券殖利率、VIX、外匯與商品報價，含近 1 月趨勢線、交易日與休市狀態。"""
    results: list[dict[str, Any]] = []
    flat_map: dict[str, dict[str, Any]] = {}
    today_tw = NOW_TW.date()

    for group in MARKET_GROUPS:
        quotes_out: list[dict[str, Any]] = []
        for item in group["quotes"]:
            sym = item["symbol"]
            qtype = item.get("quote_type", "index")
            price_str = "—"
            latest_val: float | None = None
            change_val = 0.0
            change_pct = 0.0
            change_bps = 0.0
            change_display = "暫無報價"
            direction = "flat"  # up / down / flat
            trade_date_str = ""
            is_stale = False
            extra_badge = ""
            sparkline: dict[str, Any] | None = None
            available = False

            try:
                ticker = yf.Ticker(sym)
                hist = ticker.history(period="1mo", interval="1d", auto_adjust=False)
                if hist is not None and not hist.empty:
                    closes = hist["Close"].dropna()
                    if len(closes) >= 1:
                        latest_val = float(closes.iloc[-1])
                        sparkline = build_sparkline(closes.tolist(), quote_type=qtype)
                        last_idx = closes.index[-1]
                        trade_dt = last_idx.to_pydatetime().date() if hasattr(last_idx, "to_pydatetime") else None
                        if trade_dt:
                            trade_date_str = trade_dt.strftime("%m/%d")
                            days_diff = (today_tw - trade_dt).days
                            # 超過 2 天未更新（例如週末或歐美節假日休市）給予提醒標記
                            is_stale = days_diff >= 3 or (days_diff >= 2 and today_tw.weekday() < 5)

                        if len(closes) >= 2:
                            prev_val = float(closes.iloc[-2])
                            change_val = latest_val - prev_val
                            change_pct = ((latest_val - prev_val) / prev_val) * 100.0 if prev_val else 0.0
                            change_bps = change_val * 100.0
                        available = True

                        if qtype == "yield":
                            price_str = f"{latest_val:.2f}%"
                            if change_bps > 0.05:
                                change_display = f"▲ +{change_bps:.1f} bps"
                                direction = "up"
                            elif change_bps < -0.05:
                                change_display = f"▼ {change_bps:.1f} bps"
                                direction = "down"
                            else:
                                change_display = "0.0 bps"
                        elif qtype == "vix":
                            price_str = f"{latest_val:.2f}"
                            extra_badge = vix_regime(latest_val)
                            if change_val > 0.005:
                                change_display = f"▲ +{change_val:.2f} ({change_pct:+.2f}%)"
                                direction = "up"
                            elif change_val < -0.005:
                                change_display = f"▼ {change_val:.2f} ({change_pct:+.2f}%)"
                                direction = "down"
                            else:
                                change_display = "0.00 (0.00%)"
                        else:
                            if latest_val >= 1000:
                                price_str = f"{latest_val:,.2f}"
                            elif latest_val >= 10:
                                price_str = f"{latest_val:,.2f}"
                            else:
                                price_str = f"{latest_val:,.4f}"
                            if change_pct > 0.005:
                                change_display = f"▲ +{change_pct:.2f}%"
                                direction = "up"
                            elif change_pct < -0.005:
                                change_display = f"▼ {change_pct:.2f}%"
                                direction = "down"
                            else:
                                change_display = "0.00%"
            except Exception as exc:
                print(f"[warn] yfinance failed for {sym}: {exc}")

            record = {
                **item,
                "price": price_str,
                "raw_price": latest_val,
                "change": round(change_val, 4),
                "change_pct": round(change_pct, 2),
                "change_bps": round(change_bps, 1),
                "change_display": change_display,
                "direction": direction,
                "trade_date": trade_date_str,
                "is_stale": is_stale,
                "extra_badge": extra_badge,
                "sparkline": sparkline,
                "available": available,
            }
            quotes_out.append(record)
            flat_map[sym] = record

        results.append(
            {
                "id": group["id"],
                "group": group["group"],
                "session_tag": group["session_tag"],
                "quotes": quotes_out,
            }
        )
    return results, flat_map


def compute_quant_sentiment(flat_quotes: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """
    半量化基準情緒分數（0–100）：
    結合 VIX 水位、美股四大指數漲跌與寬度、10Y 美債殖利率日變動、以及歐亞股市表現。
    """
    score = 50.0
    factors: list[str] = []

    # 1. VIX 恐慌指數權重
    vix = flat_quotes.get("^VIX")
    if vix and vix["available"] and vix["raw_price"] is not None:
        v = vix["raw_price"]
        if v < 14:
            score += 12
        elif v < 18:
            score += 6
        elif v < 22:
            score += 0
        elif v < 28:
            score -= 10
        else:
            score -= 20
        factors.append(f"VIX {v:.2f}（{vix_regime(v)}）")

    # 2. 美股四大指數寬度與均幅
    us_syms = ["^GSPC", "^IXIC", "^DJI", "^SOX"]
    us_avail = [flat_quotes[s] for s in us_syms if s in flat_quotes and flat_quotes[s]["available"]]
    if us_avail:
        up_cnt = sum(1 for q in us_avail if q["change_pct"] > 0)
        down_cnt = sum(1 for q in us_avail if q["change_pct"] < 0)
        avg_pct = sum(q["change_pct"] for q in us_avail) / len(us_avail)
        score += max(-18.0, min(18.0, avg_pct * 8.0))
        factors.append(f"美股四大指數 {up_cnt} 漲 {down_cnt} 跌（均 {avg_pct:+.2f}%）")

    # 3. 10 年期美債殖利率衝擊
    tnx = flat_quotes.get("^TNX")
    if tnx and tnx["available"] and tnx["raw_price"] is not None:
        bps = tnx["change_bps"]
        if bps >= 8:
            score -= 6
        elif bps >= 4:
            score -= 3
        elif bps <= -12:
            # 殖利率暴跌可能是避險買盤湧入，微幅扣分提醒
            score -= 2
        elif bps <= -3:
            score += 3
        factors.append(f"10Y 美債 {tnx['price']}（{bps:+.1f} bps）")

    # 4. TSM ADR / 費半風向
    tsm = flat_quotes.get("TSM")
    if tsm and tsm["available"]:
        score += max(-5.0, min(5.0, tsm["change_pct"] * 1.5))
        factors.append(f"TSM ADR {tsm['change_pct']:+.2f}%")

    # 5. 歐亞股市寬度
    intl_syms = ["^GDAXI", "^FTSE", "^STOXX50E", "^TWII", "^N225", "000001.SS", "^HSI", "^KS11", "^BSESN"]
    intl_avail = [flat_quotes[s] for s in intl_syms if s in flat_quotes and flat_quotes[s]["available"]]
    if intl_avail:
        avg_intl = sum(q["change_pct"] for q in intl_avail) / len(intl_avail)
        score += max(-8.0, min(8.0, avg_intl * 4.0))

    final_base = int(round(max(5.0, min(95.0, score))))
    return {
        "base_score": final_base,
        "factors": factors,
    }


def fetch_rss_list(feed_urls: list[str], limit_per_feed: int = 20) -> list[dict[str, Any]]:
    """抓取一組 RSS 來源（不限 12 小時），自動過濾噪音、去重並依權威度＋時效排序。"""
    seen_titles: set[str] = set()
    items: list[dict[str, Any]] = []

    for feed_url in feed_urls:
        try:
            resp = requests.get(feed_url, headers=HEADERS, timeout=15)
            resp.raise_for_status()
            parsed = feedparser.parse(resp.content)
        except Exception as exc:
            print(f"[warn] RSS failed {feed_url}: {exc}")
            continue

        for entry in parsed.entries[:limit_per_feed]:
            title = clean_html(getattr(entry, "title", ""), max_len=160)
            link = getattr(entry, "link", "").strip()
            if not title or not link or is_noise(title):
                continue

            source_name = ""
            if hasattr(entry, "source") and getattr(entry.source, "title", None):
                source_name = str(entry.source.title).strip()
            elif " - " in title:
                parts = title.rsplit(" - ", 1)
                if len(parts[1]) <= 32:
                    title, source_name = parts[0].strip(), parts[1].strip()
            if not source_name:
                source_name = "財經快訊"

            norm_title = re.sub(r"\W+", "", title.lower())[:52]
            if not norm_title or norm_title in seen_titles:
                continue
            seen_titles.add(norm_title)

            dt_utc = parse_entry_time(entry)
            summary = clean_html(getattr(entry, "summary", ""), max_len=240)
            if summary == title:
                summary = ""

            tier1 = is_tier1_source(source_name, link)
            age_hours = (
                max(0.0, (NOW_UTC - dt_utc).total_seconds() / 3600.0)
                if dt_utc
                else 48.0
            )
            # 排序權重：權威媒體優先，同時獎勵越新的新聞（不設 12 小時硬門檻）
            rank_score = (35.0 if tier1 else 0.0) - min(age_hours, 120.0) * 0.8

            items.append(
                {
                    "title": title,
                    "summary": summary,
                    "url": link,
                    "source": source_name,
                    "tier1": tier1,
                    "published_utc": dt_utc.isoformat() if dt_utc else "",
                    "published_taipei": (
                        dt_utc.astimezone(TAIPEI_TZ).strftime("%m/%d %H:%M")
                        if dt_utc
                        else "近期"
                    ),
                    "age_hours": round(age_hours, 1),
                    "rank_score": rank_score,
                }
            )

    items.sort(key=lambda x: (x["rank_score"], x["published_utc"]), reverse=True)
    return items


def fetch_region_news() -> tuple[dict[str, list[dict[str, Any]]], list[dict[str, Any]]]:
    """抓取各主要經濟體新聞（不限 12 小時）與財經行事曆素材。"""
    collected: dict[str, list[dict[str, Any]]] = {}
    for region in REGION_FEEDS:
        rid = region["id"]
        items = fetch_rss_list(region["feeds"], limit_per_feed=20)
        collected[rid] = items[:12]
        t1_cnt = sum(1 for i in collected[rid] if i["tier1"])
        print(f"[info] {region['name']}: fetched {len(items)}, selected {len(collected[rid])} (Tier1: {t1_cnt})")

    cal_items = fetch_rss_list(CALENDAR_FEEDS, limit_per_feed=15)[:10]
    print(f"[info] Calendar feeds: selected {len(cal_items)}")
    return collected, cal_items


def sentiment_label_from_score(score: int) -> str:
    if score >= 72:
        return "樂觀偏多"
    if score >= 58:
        return "謹慎偏多"
    if score >= 43:
        return "中性震盪"
    if score >= 28:
        return "謹慎防禦"
    return "避險偏空"


def build_fallback_digest(
    quant_sentiment: dict[str, Any],
    raw_news: dict[str, list[dict[str, Any]]],
) -> dict[str, Any]:
    """若 Gemini API 無法使用時的結構化備援輸出。"""
    base = quant_sentiment["base_score"]
    regions_out = []
    for reg in REGION_FEEDS:
        items = raw_news.get(reg["id"], [])
        articles = [
            {
                "title_zh": it["title"],
                "summary_zh": it["summary"] or "點擊原文連結查看完整報導。",
                "source": it["source"],
                "published_taipei": it["published_taipei"],
                "url": it["url"],
                "expectation_tag": "市場觀察",
                "sectors": [reg["name"]],
                "sentiment": "neutral",
            }
            for it in items[:5]
        ]
        regions_out.append(
            {
                "id": reg["id"],
                "name": reg["name"],
                "flag": reg["flag"],
                "sentiment": "neutral",
                "summary": f"收錄 {len(articles)} 則 {reg['name']} 最新財經快訊。",
                "articles": articles,
            }
        )

    return {
        "market_regime": "Neutral",
        "market_regime_zh": "中性震盪",
        "one_line_verdict": "已更新全球股債匯核心報價與最新各國快訊（目前為備援模式，待 Gemini API 連線後顯示深度策略解讀）。",
        "headline_summary": (
            "本報已彙整全球股市、美國公債殖利率、VIX 恐慌指數、外匯與大宗商品最新報價，以及各主要經濟體最新財經新聞。"
            "（目前未取得 Gemini AI 摘要，顯示量化指標與原始快訊標題。）"
        ),
        "overall_sentiment": {
            "score": base,
            "base_score": base,
            "ai_adjustment": 0,
            "label": sentiment_label_from_score(base),
            "reason": "依 VIX、美債殖利率與全球指數寬度計算之量化基準值。",
            "quant_factors": quant_sentiment["factors"],
        },
        "cross_asset_analysis": [
            {"pillar": "股市動能", "view": "請參考上方隔夜歐美與前日亞太指數對照圖表。"},
            {"pillar": "債市利率", "view": "留意美國 10 年期公債殖利率與 3 個月／5 年期利差變化。"},
            {"pillar": "匯率商品", "view": "追蹤美元指數、美元／台幣、黃金與原油之風險偏好信號。"},
        ],
        "tw_asia_outlook": {
            "opening_bias": "中性觀察",
            "analysis": "請搭配上方費城半導體、台積電 ADR、輝達與美元／台幣最新報價評估開盤強弱。",
            "bullish_sectors": ["權值電子"],
            "bearish_sectors": ["觀望族群"],
        },
        "key_takeaways": [
            "已納入美國公債殖利率（bps 變動）、VIX 恐慌指數、台積電 ADR 與美股期貨。",
            "新聞採不限 12 小時之最新高權威來源彙整，並標註精確台北發布時間。",
            "請確認 GitHub Secret GEMINI_API_KEY 與模型設定正常以啟用 AI 分析師解讀。",
        ],
        "calendar_events": [
            {
                "time_tw": "近期關注",
                "region_flag": "🇺🇸",
                "event": "美國總經數據、聯準會官員談話與重量級企業財報",
                "importance": "高",
                "why_it_matters": "直接影響美債殖利率與全球科技股估值。",
            }
        ],
        "regions": regions_out,
        "ai_enabled": False,
    }


def summarize_with_gemini(
    market_groups: list[dict[str, Any]],
    quant_sentiment: dict[str, Any],
    raw_news: dict[str, list[dict[str, Any]]],
    calendar_news: list[dict[str, Any]],
) -> dict[str, Any]:
    """以資深股市與總經分析師角度，呼叫 Gemini API 產生深度繁體中文晨報 JSON。"""
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        print("[warn] GEMINI_API_KEY not set; using fallback digest.")
        return build_fallback_digest(quant_sentiment, raw_news)

    try:
        from google import genai
        from google.genai import types
    except ImportError as exc:
        print(f"[warn] google-genai unavailable: {exc}")
        return build_fallback_digest(quant_sentiment, raw_news)

    compact_quotes = []
    for g in market_groups:
        lines = []
        for q in g["quotes"]:
            if q["available"]:
                stale_note = " [休市沿用]" if q["is_stale"] else ""
                extra = f" ({q['extra_badge']})" if q["extra_badge"] else ""
                lines.append(
                    f"  - {q['name']}: {q['price']} {q['change_display']}{extra} (交易日:{q['trade_date']}{stale_note})"
                )
        if lines:
            compact_quotes.append(f"[{g['group']}]\n" + "\n".join(lines))

    compact_news: dict[str, list[dict[str, Any]]] = {}
    for reg in REGION_FEEDS:
        rid = reg["id"]
        compact_news[rid] = [
            {
                "title": it["title"],
                "summary": it["summary"][:160],
                "source": it["source"],
                "tier1": it["tier1"],
                "time_tw": it["published_taipei"],
                "url": it["url"],
            }
            for it in raw_news.get(rid, [])[:10]
        ]

    compact_calendar = [
        {
            "title": it["title"],
            "summary": it["summary"][:140],
            "source": it["source"],
            "time_tw": it["published_taipei"],
        }
        for it in calendar_news[:8]
    ]

    base_score = quant_sentiment["base_score"]
    quant_factors_str = "；".join(quant_sentiment["factors"]) or "無足夠量化數據"

    prompt = f"""你是一位擁有 15 年經驗的**華爾街與台股雙棲資深股市策略分析師**，正在為台北時間 {NOW_TW.strftime('%Y/%m/%d %H:%M')}（亞股與台股 09:00 開盤前）撰寫一份高密度、實戰導向的**繁體中文**「每日全球市場晨報」。

【嚴格紀律】
1. 全部輸出使用**繁體中文（台灣專業財經與投資圈用語）**。
2. **嚴格忠於提供的報價與新聞素材**，絕不編造數字、報價、財報數據或連結。若標記 `[休市沿用]`（如歐美假日或週末），請在分析中明確說明休市／交投清淡，不可誤說成昨晚大波動。
3. **跨區域去重原則**：同一件全球大事（如 Fed 談話、台積電消息）只能放在最主要的區域詳述；其他區域若提及，必須從「對當地的連鎖影響」切入，不可重複同一則新聞。
4. 每則精選新聞的 `url` **必須原封不動**使用輸入素材對應新聞的 `url`。優先挑選 `tier1: true` 的高權威財經媒體。
5. **預期差與受影響板塊**：凡涉及財報、通膨、就業、利率決議的新聞，請在 `expectation_tag` 標註 `"優於預期"`、`"符合預期"`、`"低於預期"`、`"政策動向"`、`"事件衝擊"` 或 `"市場觀察"`，並在 `sectors` 列出 1～2 個具體受影響產業（如 `["半導體", "AI伺服器"]`）。
6. **半量化情緒計分**：系統已依據硬數據算出量化基準分 `base_score = {base_score}`（依據：{quant_factors_str}）。請根據新聞突發利多／利空給予 `-15` 到 `+15` 的整數調整值 `ai_adjustment`，切勿大幅偏離客觀市場數據。
7. 每個區域（id 必須固定為：`us`, `cn`, `eu`, `jp`, `tw`, `kr`, `in`, `commodities`）挑選最具市場影響力的 3～5 則新聞。
8. `sentiment` 只能是 `"bullish"`、`"neutral"` 或 `"bearish"`。

【最新全球市場核心數據】
{chr(10).join(compact_quotes)}

【各主要經濟體最新新聞素材（不限 12 小時，JSON）】
{json.dumps(compact_news, ensure_ascii=False)}

【近期財經行事曆／事件新聞素材（JSON）】
{json.dumps(compact_calendar, ensure_ascii=False)}

請只輸出合法 JSON，結構如下：
{{
  "market_regime": "Risk-On | Neutral | Risk-Off（三選一）",
  "market_regime_zh": "風險偏好（偏多） | 震盪觀望 | 避險防禦（偏空）",
  "one_line_verdict": "一句 35 字以內的開盤定調結論（給只有 30 秒的交易員看）",
  "headline_summary": "3句以內講清全球資金主線、核心驅動因子與休市／交易狀態",
  "ai_adjustment": 0,
  "sentiment_reason": "1-2句說明結合量化指標與新聞面後的情緒解讀",
  "cross_asset_analysis": [
    {{"pillar": "股市主線", "view": "隔夜歐美與亞股之間的動能傳導與風格切換（價值 vs 成長）"}},
    {{"pillar": "債市定價", "view": "美債殖利率變動對科技股估值與市場降息預期的訊號"}},
    {{"pillar": "匯率與商品", "view": "美元、亞幣、黃金、原油／銅是否確認股市方向或出現背離"}}
  ],
  "tw_asia_outlook": {{
    "opening_bias": "偏多開高 | 區間震盪 | 承壓整理",
    "analysis": "2-3句具體分析費半、台積電 ADR、輝達與美元／台幣對今日亞股與台股 09:00 開盤的實戰影響",
    "bullish_sectors": ["潛在受惠族群1", "潛在受惠族群2"],
    "bearish_sectors": ["潛在承壓族群1", "潛在承壓族群2"]
  }},
  "key_takeaways": [
    "核心交易重點 1（帶數字或具體事件）",
    "核心交易重點 2",
    "核心交易重點 3"
  ],
  "calendar_events": [
    {{
      "time_tw": "如 12/26 21:30 或 本週焦點",
      "region_flag": "🇺🇸",
      "event": "具體總經數據、央行會議或重點財報名稱",
      "importance": "高 | 中",
      "why_it_matters": "一句話說明市場看點與預期差風險"
    }}
  ],
  "regions": [
    {{
      "id": "us",
      "name": "美國",
      "flag": "🇺🇸",
      "sentiment": "bullish",
      "summary": "1-2句該市場資金焦點與政策脈絡",
      "articles": [
        {{
          "title_zh": "精準翻譯與改寫的繁體中文標題",
          "summary_zh": "2句精簡重點摘要，點出市場影響與預期差",
          "source": "來源媒體",
          "published_taipei": "MM/DD HH:MM",
          "url": "原始新聞連結",
          "expectation_tag": "優於預期 | 符合預期 | 低於預期 | 政策動向 | 事件衝擊 | 市場觀察",
          "sectors": ["產業標籤1", "產業標籤2"],
          "sentiment": "bullish"
        }}
      ]
    }}
  ]
}}
"""

    client = genai.Client(api_key=api_key)
    preferred_model = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"
    model_candidates = [preferred_model]
    for fallback_model in ("gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-2.5-flash"):
        if fallback_model not in model_candidates:
            model_candidates.append(fallback_model)

    for model_name in model_candidates:
        try:
            print(f"[info] Calling Gemini model: {model_name}")
            response = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    temperature=0.25,
                ),
            )
            text = (response.text or "").strip()
            if text.startswith("```"):
                text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.S).strip()
            data = json.loads(text)

            # 合併半量化分數與 AI 修正值（限制在 ±15）
            raw_adj = data.get("ai_adjustment", 0)
            try:
                ai_adj = max(-15, min(15, int(round(float(raw_adj)))))
            except (TypeError, ValueError):
                ai_adj = 0
            final_score = max(0, min(100, base_score + ai_adj))
            data["overall_sentiment"] = {
                "score": final_score,
                "base_score": base_score,
                "ai_adjustment": ai_adj,
                "label": sentiment_label_from_score(final_score),
                "reason": data.get("sentiment_reason", "結合量化指標與新聞面綜合評估。"),
                "quant_factors": quant_sentiment["factors"],
            }

            # 確保 market_regime 正規化
            regime = str(data.get("market_regime", "Neutral")).strip()
            if regime not in ("Risk-On", "Neutral", "Risk-Off"):
                regime = "Risk-On" if final_score >= 58 else ("Risk-Off" if final_score <= 42 else "Neutral")
            data["market_regime"] = regime
            if not data.get("market_regime_zh"):
                data["market_regime_zh"] = {
                    "Risk-On": "風險偏好（偏多）",
                    "Neutral": "震盪觀望",
                    "Risk-Off": "避險防禦（偏空）",
                }[regime]

            # 防禦性補齊可能缺漏的欄位，確保模板渲染絕對不報錯
            if not isinstance(data.get("key_takeaways"), list):
                data["key_takeaways"] = []
            if not isinstance(data.get("cross_asset_analysis"), list):
                data["cross_asset_analysis"] = []
            if not isinstance(data.get("calendar_events"), list):
                data["calendar_events"] = []
            if not isinstance(data.get("tw_asia_outlook"), dict):
                data["tw_asia_outlook"] = {
                    "opening_bias": "中性觀察",
                    "analysis": "請搭配上方費城半導體、台積電 ADR 與美元／台幣報價評估開盤氣勢。",
                    "bullish_sectors": [],
                    "bearish_sectors": [],
                }
            else:
                if not isinstance(data["tw_asia_outlook"].get("bullish_sectors"), list):
                    data["tw_asia_outlook"]["bullish_sectors"] = []
                if not isinstance(data["tw_asia_outlook"].get("bearish_sectors"), list):
                    data["tw_asia_outlook"]["bearish_sectors"] = []
            data["one_line_verdict"] = str(data.get("one_line_verdict") or "").strip()
            data["headline_summary"] = str(data.get("headline_summary") or "全球主要市場最新晨間整理。").strip()

            # 正規化 8 大區域
            ai_regions = {r.get("id"): r for r in data.get("regions", []) if isinstance(r, dict)}
            normalized_regions = []
            for reg in REGION_FEEDS:
                rid = reg["id"]
                item = ai_regions.get(rid)
                if item and isinstance(item.get("articles"), list) and item.get("articles"):
                    item["id"] = rid
                    item["name"] = reg["name"]
                    item["flag"] = reg["flag"]
                    if item.get("sentiment") not in ("bullish", "neutral", "bearish"):
                        item["sentiment"] = "neutral"
                    clean_articles = []
                    for art in item["articles"]:
                        if not isinstance(art, dict):
                            continue
                        raw_sec = art.get("sectors")
                        art["sectors"] = [str(s) for s in raw_sec if s] if isinstance(raw_sec, list) else []
                        art["expectation_tag"] = str(art.get("expectation_tag") or "市場觀察")
                        clean_articles.append(art)
                    item["articles"] = clean_articles
                    normalized_regions.append(item)
                else:
                    fallback_items = raw_news.get(rid, [])[:4]
                    normalized_regions.append(
                        {
                            "id": rid,
                            "name": reg["name"],
                            "flag": reg["flag"],
                            "sentiment": "neutral",
                            "summary": f"收錄 {len(fallback_items)} 則最新財經動態。",
                            "articles": [
                                {
                                    "title_zh": it["title"],
                                    "summary_zh": it["summary"] or "點擊原文連結查看完整報導。",
                                    "source": it["source"],
                                    "published_taipei": it["published_taipei"],
                                    "url": it["url"],
                                    "expectation_tag": "市場觀察",
                                    "sectors": [reg["name"]],
                                    "sentiment": "neutral",
                                }
                                for it in fallback_items
                            ],
                        }
                    )
            data["regions"] = normalized_regions
            data["ai_enabled"] = True
            data["model_used"] = model_name
            return data
        except Exception as exc:
            print(f"[warn] Gemini {model_name} failed: {exc}")

    return build_fallback_digest(quant_sentiment, raw_news)


def update_archive(report_date: str, headline: str, sentiment_label: str, score: int) -> list[dict[str, Any]]:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    archive: list[dict[str, Any]] = []
    if ARCHIVE_PATH.exists():
        try:
            archive = json.loads(ARCHIVE_PATH.read_text(encoding="utf-8"))
        except Exception:
            archive = []

    archive = [entry for entry in archive if entry.get("date") != report_date]
    archive.insert(
        0,
        {
            "date": report_date,
            "file": f"reports/{report_date}.html",
            "headline": headline[:80] + ("…" if len(headline) > 80 else ""),
            "sentiment_label": sentiment_label,
            "score": score,
        },
    )
    archive.sort(key=lambda x: x.get("date", ""), reverse=True)
    archive = archive[:MAX_ARCHIVE_DAYS]
    ARCHIVE_PATH.write_text(json.dumps(archive, ensure_ascii=False, indent=2), encoding="utf-8")
    return archive


def build_split_charts(market_groups: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """將隔夜歐美盤與前日亞太盤拆成兩張獨立圖表，避免跨時區混淆。"""
    overnight_labels: list[str] = []
    overnight_values: list[float] = []
    asia_labels: list[str] = []
    asia_values: list[float] = []

    for g in market_groups:
        gid = g["id"]
        if gid in ("us_core", "eu_indices"):
            for q in g["quotes"]:
                if q["available"] and q["symbol"] not in ("ES=F", "NQ=F"):
                    date_suffix = f" ({q['trade_date']})" if q["trade_date"] else ""
                    overnight_labels.append(f"{q['flag']} {q['name']}{date_suffix}")
                    overnight_values.append(q["change_pct"])
        elif gid == "asia_indices":
            for q in g["quotes"]:
                if q["available"]:
                    date_suffix = f" ({q['trade_date']})" if q["trade_date"] else ""
                    asia_labels.append(f"{q['flag']} {q['name']}{date_suffix}")
                    asia_values.append(q["change_pct"])

    return {
        "overnight": {"labels": overnight_labels, "values": overnight_values},
        "asia": {"labels": asia_labels, "values": asia_values},
    }


def build_hero_kpis(flat_quotes: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """30 秒極速版頂部核心 KPI 膠囊。"""
    picks = [
        ("^GSPC", "S&P 500"),
        ("^SOX", "費城半導體"),
        ("TSM", "台積電 ADR"),
        ("^TNX", "10Y 美債"),
        ("^VIX", "VIX 恐慌"),
        ("TWD=X", "美元/台幣"),
    ]
    kpis = []
    for sym, label in picks:
        q = flat_quotes.get(sym)
        if q and q["available"]:
            kpis.append(
                {
                    "label": label,
                    "price": q["price"],
                    "change_display": q["change_display"],
                    "direction": q["direction"],
                    "trade_date": q["trade_date"],
                    "is_stale": q["is_stale"],
                    "quote_type": q["quote_type"],
                }
            )
    return kpis


def render_reports(
    market_groups: list[dict[str, Any]],
    flat_quotes: dict[str, dict[str, Any]],
    digest: dict[str, Any],
    archive: list[dict[str, Any]],
) -> None:
    env = Environment(
        loader=FileSystemLoader(str(TEMPLATE_DIR)),
        autoescape=select_autoescape(["html", "xml"]),
    )
    template = env.get_template("report.html")

    total_articles = sum(len(r.get("articles", [])) for r in digest.get("regions", []))
    split_charts = build_split_charts(market_groups)
    hero_kpis = build_hero_kpis(flat_quotes)

    score = max(0, min(100, int(digest.get("overall_sentiment", {}).get("score", 50))))
    gauge_angle = -90 + (score / 100.0) * 180.0

    # 檢查是否有任何主要美歐市場處於休市沿用狀態
    us_stale = any(
        flat_quotes.get(s, {}).get("is_stale", False) for s in ("^GSPC", "^IXIC", "^SOX")
    )

    common_ctx = {
        "report_date": REPORT_DATE,
        "generated_at_tw": NOW_TW.strftime("%Y/%m/%d %H:%M"),
        "market_groups": market_groups,
        "hero_kpis": hero_kpis,
        "us_stale": us_stale,
        "digest": digest,
        "total_articles": total_articles,
        "charts_json": json.dumps(split_charts, ensure_ascii=False),
        "gauge_score": score,
        "gauge_angle": round(gauge_angle, 1),
        "archive": archive,
    }

    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    index_html = template.render(**common_ctx, base_prefix="", is_archive_page=False)
    (DOCS_DIR / "index.html").write_text(index_html, encoding="utf-8")

    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    archive_html = template.render(**common_ctx, base_prefix="../", is_archive_page=True)
    (REPORTS_DIR / f"{REPORT_DATE}.html").write_text(archive_html, encoding="utf-8")

    print(f"[done] Generated docs/index.html and docs/reports/{REPORT_DATE}.html")


def main() -> None:
    print(f"[start] Daily Global Market News (Analyst Edition) for {REPORT_DATE} (TW)")

    market_groups, flat_quotes = fetch_market_quotes()
    quant_sentiment = compute_quant_sentiment(flat_quotes)
    print(f"[quant] Base score: {quant_sentiment['base_score']} | {quant_sentiment['factors']}")

    raw_news, calendar_news = fetch_region_news()
    digest = summarize_with_gemini(market_groups, quant_sentiment, raw_news, calendar_news)

    sentiment = digest.get("overall_sentiment", {})
    archive = update_archive(
        report_date=REPORT_DATE,
        headline=digest.get("one_line_verdict") or digest.get("headline_summary", "全球市場晨報"),
        sentiment_label=sentiment.get("label", "中性"),
        score=int(sentiment.get("score", 50)),
    )
    render_reports(market_groups, flat_quotes, digest, archive)


if __name__ == "__main__":
    main()
