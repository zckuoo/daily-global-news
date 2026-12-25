#!/usr/bin/env python3
"""
每日全球市場晨報產生器
收集過去 12 小時全球主要經濟體最新市場消息與金融指數，
透過 Gemini API 翻譯與摘要成繁體中文，產出圖文並茂的響應式網頁報告至 docs/。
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
CUTOFF_UTC = NOW_UTC - timedelta(hours=12)
CUTOFF_TW = CUTOFF_UTC.astimezone(TAIPEI_TZ)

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

# ---------- 全球市場指標清單 ----------
MARKET_GROUPS = [
    {
        "group": "美股主要指數",
        "items": [
            {"symbol": "^GSPC", "name": "S&P 500", "region": "美國", "flag": "🇺🇸"},
            {"symbol": "^IXIC", "name": "那斯達克", "region": "美國", "flag": "🇺🇸"},
            {"symbol": "^DJI", "name": "道瓊工業", "region": "美國", "flag": "🇺🇸"},
            {"symbol": "^SOX", "name": "費城半導體", "region": "美國", "flag": "🇺🇸"},
        ],
    },
    {
        "group": "歐洲主要指數",
        "items": [
            {"symbol": "^GDAXI", "name": "德國 DAX", "region": "德國", "flag": "🇩🇪"},
            {"symbol": "^FTSE", "name": "英國富時 100", "region": "英國", "flag": "🇬🇧"},
            {"symbol": "^FCHI", "name": "法國 CAC 40", "region": "法國", "flag": "🇫🇷"},
            {"symbol": "^STOXX50E", "name": "歐洲斯托克 50", "region": "歐元區", "flag": "🇪🇺"},
        ],
    },
    {
        "group": "亞太主要指數",
        "items": [
            {"symbol": "^TWII", "name": "台灣加權", "region": "台灣", "flag": "🇹🇼"},
            {"symbol": "^N225", "name": "日經 225", "region": "日本", "flag": "🇯🇵"},
            {"symbol": "000001.SS", "name": "上證指數", "region": "中國", "flag": "🇨🇳"},
            {"symbol": "^HSI", "name": "香港恒生", "region": "香港", "flag": "🇭🇰"},
            {"symbol": "^KS11", "name": "韓國 KOSPI", "region": "南韓", "flag": "🇰🇷"},
            {"symbol": "^BSESN", "name": "印度 Sensex", "region": "印度", "flag": "🇮🇳"},
        ],
    },
    {
        "group": "外匯・商品・加密貨幣",
        "items": [
            {"symbol": "DX-Y.NYB", "name": "美元指數", "region": "外匯", "flag": "💵"},
            {"symbol": "TWD=X", "name": "美元/台幣", "region": "外匯", "flag": "🇹🇼"},
            {"symbol": "JPY=X", "name": "美元/日圓", "region": "外匯", "flag": "🇯🇵"},
            {"symbol": "GC=F", "name": "黃金期貨", "region": "商品", "flag": "🥇"},
            {"symbol": "CL=F", "name": "WTI 原油", "region": "商品", "flag": "🛢️"},
            {"symbol": "BTC-USD", "name": "比特幣", "region": "加密貨幣", "flag": "₿"},
        ],
    },
]


def _gnews_rss(query: str, hl: str = "en-US", gl: str = "US", ceid: str = "US:en") -> str:
    return (
        f"https://news.google.com/rss/search?"
        f"q={quote_plus(query + ' when:1d')}&hl={hl}&gl={gl}&ceid={ceid}"
    )


# ---------- 各國 RSS 新聞來源 ----------
REGION_FEEDS: list[dict[str, Any]] = [
    {
        "id": "us",
        "name": "美國",
        "flag": "🇺🇸",
        "feeds": [
            "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=100003114",
            "https://feeds.content.dowjones.io/public/rss/mw_topstories",
            _gnews_rss("US stock market Fed economy Wall Street"),
        ],
    },
    {
        "id": "cn",
        "name": "中國與香港",
        "flag": "🇨🇳",
        "feeds": [
            _gnews_rss("中國 經濟 股市 央行", hl="zh-TW", gl="TW", ceid="TW:zh-Hant"),
            _gnews_rss("China economy PBOC stock market Hong Kong Hang Seng"),
        ],
    },
    {
        "id": "eu",
        "name": "歐洲與英國",
        "flag": "🇪🇺",
        "feeds": [
            "https://feeds.bbci.co.uk/news/business/rss.xml",
            _gnews_rss("Europe ECB UK Bank of England DAX FTSE economy markets"),
        ],
    },
    {
        "id": "jp",
        "name": "日本",
        "flag": "🇯🇵",
        "feeds": [
            _gnews_rss("日本 股市 日經 央行 日圓", hl="zh-TW", gl="TW", ceid="TW:zh-Hant"),
            _gnews_rss("Japan Nikkei BOJ yen economy market"),
        ],
    },
    {
        "id": "tw",
        "name": "台灣",
        "flag": "🇹🇼",
        "feeds": [
            _gnews_rss("台股 台積電 台灣 經濟 央行", hl="zh-TW", gl="TW", ceid="TW:zh-Hant"),
            _gnews_rss("台灣 財經 外資 匯率", hl="zh-TW", gl="TW", ceid="TW:zh-Hant"),
        ],
    },
    {
        "id": "kr",
        "name": "南韓",
        "flag": "🇰🇷",
        "feeds": [
            _gnews_rss("South Korea KOSPI Samsung economy won Bank of Korea"),
            _gnews_rss("韓國 股市 經濟 央行", hl="zh-TW", gl="TW", ceid="TW:zh-Hant"),
        ],
    },
    {
        "id": "in",
        "name": "印度",
        "flag": "🇮🇳",
        "feeds": [
            "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms",
            _gnews_rss("India Sensex Nifty RBI economy market"),
        ],
    },
    {
        "id": "commodities",
        "name": "大宗商品與匯率",
        "flag": "🌐",
        "feeds": [
            _gnews_rss("crude oil gold price US dollar forex bitcoin market"),
            _gnews_rss("黃金 原油 美元 比特幣 市場", hl="zh-TW", gl="TW", ceid="TW:zh-Hant"),
        ],
    },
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


def fetch_market_quotes() -> list[dict[str, Any]]:
    """抓取全球主要指數、外匯與大宗商品最新報價與漲跌幅。"""
    results: list[dict[str, Any]] = []
    for group in MARKET_GROUPS:
        items_out: list[dict[str, Any]] = []
        for item in group["items"]:
            sym = item["symbol"]
            price_str = "—"
            change_val = 0.0
            change_pct = 0.0
            available = False
            try:
                ticker = yf.Ticker(sym)
                hist = ticker.history(period="5d", interval="1d", auto_adjust=False)
                if hist is not None and not hist.empty:
                    closes = hist["Close"].dropna()
                    if len(closes) >= 2:
                        latest = float(closes.iloc[-1])
                        prev = float(closes.iloc[-2])
                        change_val = latest - prev
                        change_pct = ((latest - prev) / prev) * 100.0 if prev else 0.0
                        available = True
                    elif len(closes) == 1:
                        latest = float(closes.iloc[-1])
                        available = True
                    if available:
                        if latest >= 1000:
                            price_str = f"{latest:,.2f}"
                        elif latest >= 10:
                            price_str = f"{latest:,.2f}"
                        else:
                            price_str = f"{latest:,.4f}"
            except Exception as exc:
                print(f"[warn] yfinance failed for {sym}: {exc}")

            items_out.append(
                {
                    **item,
                    "price": price_str,
                    "change": round(change_val, 2),
                    "change_pct": round(change_pct, 2),
                    "available": available,
                }
            )
        results.append({"group": group["group"], "items": items_out})
    return results


def fetch_region_news() -> dict[str, list[dict[str, Any]]]:
    """抓取各區域過去 12 小時內的最新新聞（若不足則保留該區域最新幾則）。"""
    collected: dict[str, list[dict[str, Any]]] = {}

    for region in REGION_FEEDS:
        rid = region["id"]
        seen_titles: set[str] = set()
        recent_items: list[dict[str, Any]] = []
        fallback_items: list[dict[str, Any]] = []

        for feed_url in region["feeds"]:
            try:
                resp = requests.get(feed_url, headers=HEADERS, timeout=15)
                resp.raise_for_status()
                parsed = feedparser.parse(resp.content)
            except Exception as exc:
                print(f"[warn] RSS failed ({rid}) {feed_url}: {exc}")
                continue

            for entry in parsed.entries[:20]:
                title = clean_html(getattr(entry, "title", ""), max_len=160)
                link = getattr(entry, "link", "").strip()
                if not title or not link:
                    continue
                norm_title = re.sub(r"\W+", "", title.lower())[:50]
                if norm_title in seen_titles:
                    continue
                seen_titles.add(norm_title)

                source_name = ""
                if hasattr(entry, "source") and getattr(entry.source, "title", None):
                    source_name = str(entry.source.title).strip()
                elif " - " in title:
                    parts = title.rsplit(" - ", 1)
                    if len(parts[1]) <= 30:
                        title, source_name = parts[0].strip(), parts[1].strip()
                if not source_name:
                    source_name = "財經快訊"

                dt_utc = parse_entry_time(entry)
                summary = clean_html(getattr(entry, "summary", ""), max_len=240)
                if summary == title:
                    summary = ""

                item = {
                    "title": title,
                    "summary": summary,
                    "url": link,
                    "source": source_name,
                    "published_utc": dt_utc.isoformat() if dt_utc else "",
                    "published_taipei": (
                        dt_utc.astimezone(TAIPEI_TZ).strftime("%m/%d %H:%M")
                        if dt_utc
                        else "近期"
                    ),
                    "within_12h": bool(dt_utc and dt_utc >= CUTOFF_UTC),
                }

                if item["within_12h"]:
                    recent_items.append(item)
                else:
                    fallback_items.append(item)

        recent_items.sort(key=lambda x: x["published_utc"], reverse=True)
        fallback_items.sort(key=lambda x: x["published_utc"], reverse=True)

        chosen = recent_items[:10]
        if len(chosen) < 4:
            chosen.extend(fallback_items[: max(0, 6 - len(chosen))])

        collected[rid] = chosen[:10]
        print(f"[info] {region['name']}: {len(recent_items)} in 12h, selected {len(collected[rid])}")

    return collected


def build_fallback_digest(
    market_groups: list[dict[str, Any]], raw_news: dict[str, list[dict[str, Any]]]
) -> dict[str, Any]:
    """若無 Gemini API Key 或呼叫失敗時，產生乾淨可用的備援晨報結構。"""
    regions_out = []
    for reg in REGION_FEEDS:
        items = raw_news.get(reg["id"], [])
        articles = [
            {
                "title_zh": it["title"],
                "summary_zh": it["summary"] or "點擊原文連結查看完整內容。",
                "source": it["source"],
                "published_taipei": it["published_taipei"],
                "url": it["url"],
                "impact_tag": "市場動態",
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
                "summary": f"共收錄 {len(articles)} 則 {reg['name']} 相關最新財經快訊。",
                "articles": articles,
            }
        )

    return {
        "headline_summary": (
            "本報已自動彙整過去 12 小時全球主要經濟體金融市場指數與最新財經新聞。"
            "（提示：尚未啟用或未取得 Gemini AI 摘要，目前顯示原始新聞標題；"
            "確認已設定 GitHub Secret `GEMINI_API_KEY` 後將自動產出繁體中文深度整理。）"
        ),
        "overall_sentiment": {
            "score": 50,
            "label": "中性觀望",
            "reason": "未執行 AI 情緒分析，顯示基準中性值。",
        },
        "key_takeaways": [
            "涵蓋美國、中國與香港、歐洲與英國、日本、台灣、南韓、印度及大宗商品市場。",
            "上方圖表與數據卡已更新各國最新市場指數漲跌幅。",
            "請確認 GEMINI_API_KEY 已正確設定以啟用自動翻譯與多空解讀。",
        ],
        "watchpoints": [
            "留意美國與主要央行官員談話及通膨／就業數據發布。",
            "關注美元指數、美債殖利率與油金價格波動。",
            "追蹤亞股開盤與外資進出動向。",
        ],
        "regions": regions_out,
        "ai_enabled": False,
    }


def summarize_with_gemini(
    market_groups: list[dict[str, Any]], raw_news: dict[str, list[dict[str, Any]]]
) -> dict[str, Any]:
    """使用 Gemini API 將全球新聞與數據翻譯、濃縮並分析市場情緒（繁體中文 JSON）。"""
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        print("[warn] GEMINI_API_KEY not set; using fallback digest.")
        return build_fallback_digest(market_groups, raw_news)

    try:
        from google import genai
        from google.genai import types
    except ImportError as exc:
        print(f"[warn] google-genai unavailable: {exc}")
        return build_fallback_digest(market_groups, raw_news)

    # 精簡輸入資料以控制 token 並提升品質
    compact_quotes = []
    for g in market_groups:
        for it in g["items"]:
            if it["available"]:
                compact_quotes.append(
                    f"{it['name']}({it['region']}): {it['price']} ({it['change_pct']:+.2f}%)"
                )

    compact_news: dict[str, list[dict[str, str]]] = {}
    for reg in REGION_FEEDS:
        rid = reg["id"]
        compact_news[rid] = [
            {
                "title": it["title"],
                "summary": it["summary"][:160],
                "source": it["source"],
                "time": it["published_taipei"],
                "url": it["url"],
            }
            for it in raw_news.get(rid, [])[:8]
        ]

    prompt = f"""你是一位資深全球總體經濟與金融市場主編，請根據以下「過去 12 小時」（台北時間 {CUTOFF_TW.strftime('%Y/%m/%d %H:%M')} 至 {NOW_TW.strftime('%Y/%m/%d %H:%M')}）的市場指數數據與各國新聞來源，撰寫一份專業、客觀、易讀的**繁體中文**「每日全球市場晨報」。

【嚴格規定】
1. 全部內容使用**繁體中文（台灣慣用財經用語）**。
2. 嚴格忠於提供的數據與新聞，絕不編造數字、事件或連結。
3. 每則精選新聞的 `url` 必須原封不動使用下方輸入資料中對應新聞的 `url`。
4. 每個區域（id 必須與下方相同：`us`, `cn`, `eu`, `jp`, `tw`, `kr`, `in`, `commodities`）挑選最具市場影響力的 3～5 則新聞。
5. `sentiment` 只能是 `"bullish"`、`"neutral"` 或 `"bearish"` 其中之一。
6. `overall_sentiment.score` 為 0～100 整數（0 極度恐慌 / 50 中性 / 100 極度樂觀）。

【最新全球市場數據】
{chr(10).join(compact_quotes)}

【各國新聞素材（JSON）】
{json.dumps(compact_news, ensure_ascii=False)}

請只輸出合法 JSON，格式如下：
{{
  "headline_summary": "3句以內概括過去12小時全球市場主軸與資金情緒",
  "overall_sentiment": {{
    "score": 55,
    "label": "謹慎偏多",
    "reason": "1句說明判斷依據"
  }},
  "key_takeaways": [
    "核心重點 1",
    "核心重點 2",
    "核心重點 3"
  ],
  "watchpoints": [
    "今日關注焦點 1",
    "今日關注焦點 2",
    "今日關注焦點 3"
  ],
  "regions": [
    {{
      "id": "us",
      "name": "美國",
      "flag": "🇺🇸",
      "sentiment": "bullish",
      "summary": "1-2句該區域重點脈絡",
      "articles": [
        {{
          "title_zh": "精準翻譯與改寫的繁體中文標題",
          "summary_zh": "2句精簡重點摘要與市場影響",
          "source": "來源媒體",
          "published_taipei": "MM/DD HH:MM",
          "url": "原始新聞連結",
          "impact_tag": "例如：貨幣政策／財報／科技股／總經數據／原物料",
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
                    temperature=0.3,
                ),
            )
            text = (response.text or "").strip()
            if text.startswith("```"):
                text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.S).strip()
            data = json.loads(text)

            # 確保區域順序與旗幟一致
            region_meta = {r["id"]: r for r in REGION_FEEDS}
            ai_regions = {r.get("id"): r for r in data.get("regions", []) if isinstance(r, dict)}
            normalized_regions = []
            for reg in REGION_FEEDS:
                rid = reg["id"]
                item = ai_regions.get(rid)
                if item and item.get("articles"):
                    item["id"] = rid
                    item["name"] = reg["name"]
                    item["flag"] = reg["flag"]
                    if item.get("sentiment") not in ("bullish", "neutral", "bearish"):
                        item["sentiment"] = "neutral"
                    normalized_regions.append(item)
                else:
                    # 補上該區域原始新聞避免缺漏
                    fallback_items = raw_news.get(rid, [])[:4]
                    normalized_regions.append(
                        {
                            "id": rid,
                            "name": reg["name"],
                            "flag": reg["flag"],
                            "sentiment": "neutral",
                            "summary": f"收錄 {len(fallback_items)} 則最新動態。",
                            "articles": [
                                {
                                    "title_zh": it["title"],
                                    "summary_zh": it["summary"] or "點擊原文連結查看完整報導。",
                                    "source": it["source"],
                                    "published_taipei": it["published_taipei"],
                                    "url": it["url"],
                                    "impact_tag": "市場動態",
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

    return build_fallback_digest(market_groups, raw_news)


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


def build_chart_data(market_groups: list[dict[str, Any]]) -> dict[str, Any]:
    labels: list[str] = []
    values: list[float] = []
    for g in market_groups[:3]:  # 美股、歐洲、亞太主要指數
        for it in g["items"]:
            if it["available"]:
                labels.append(f"{it['flag']} {it['name']}")
                values.append(it["change_pct"])
    return {"labels": labels, "values": values}


def render_reports(
    market_groups: list[dict[str, Any]],
    digest: dict[str, Any],
    archive: list[dict[str, Any]],
) -> None:
    env = Environment(
        loader=FileSystemLoader(str(TEMPLATE_DIR)),
        autoescape=select_autoescape(["html", "xml"]),
    )
    template = env.get_template("report.html")

    total_articles = sum(len(r.get("articles", [])) for r in digest.get("regions", []))
    chart_data = build_chart_data(market_groups)

    # SVG 半圓儀表指針角度 (-90° ~ +90°)
    score = max(0, min(100, int(digest.get("overall_sentiment", {}).get("score", 50))))
    gauge_angle = -90 + (score / 100.0) * 180.0

    common_ctx = {
        "report_date": REPORT_DATE,
        "generated_at_tw": NOW_TW.strftime("%Y/%m/%d %H:%M"),
        "window_start_tw": CUTOFF_TW.strftime("%Y/%m/%d %H:%M"),
        "window_end_tw": NOW_TW.strftime("%Y/%m/%d %H:%M"),
        "market_groups": market_groups,
        "digest": digest,
        "total_articles": total_articles,
        "chart_data_json": json.dumps(chart_data, ensure_ascii=False),
        "gauge_score": score,
        "gauge_angle": round(gauge_angle, 1),
        "archive": archive,
    }

    # 1. 首頁 docs/index.html（使用相對路徑 reports/YYYY-MM-DD.html）
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    index_html = template.render(**common_ctx, base_prefix="", is_archive_page=False)
    (DOCS_DIR / "index.html").write_text(index_html, encoding="utf-8")

    # 2. 日期存檔 docs/reports/YYYY-MM-DD.html（使用上一層相對路徑 ../）
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    archive_html = template.render(**common_ctx, base_prefix="../", is_archive_page=True)
    (REPORTS_DIR / f"{REPORT_DATE}.html").write_text(archive_html, encoding="utf-8")

    print(f"[done] Generated docs/index.html and docs/reports/{REPORT_DATE}.html")


def main() -> None:
    print(f"[start] Daily Global Market News for {REPORT_DATE} (TW)")
    print(f"[window] {CUTOFF_TW.isoformat()} -> {NOW_TW.isoformat()}")

    market_groups = fetch_market_quotes()
    raw_news = fetch_region_news()
    digest = summarize_with_gemini(market_groups, raw_news)

    sentiment = digest.get("overall_sentiment", {})
    archive = update_archive(
        report_date=REPORT_DATE,
        headline=digest.get("headline_summary", "全球市場晨報"),
        sentiment_label=sentiment.get("label", "中性"),
        score=int(sentiment.get("score", 50)),
    )
    render_reports(market_groups, digest, archive)


if __name__ == "__main__":
    main()
