"""Verified RSS news aggregator with 30-hour freshness filtering and deduplication."""

from __future__ import annotations

import calendar
import difflib
import html
import logging
import re
import unicodedata
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Dict, List, Optional, Set, Tuple

import feedparser
import requests

from .config import (
    CATEGORY_LABELS,
    CATEGORY_LIMITS,
    FeedSource,
    HTTP_TIMEOUT_SECONDS,
    HTTP_USER_AGENT,
    NEWS_MAX_AGE_HOURS,
    RSS_FEEDS,
)

logger = logging.getLogger(__name__)

TAG_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"\s+")
PUNCT_RE = re.compile(r"[^a-z0-9\s]")

SPANISH_STOPWORDS: Set[str] = {
    "el", "la", "los", "las", "un", "una", "unos", "unas", "de", "del", "al",
    "a", "en", "con", "por", "para", "sobre", "tras", "entre", "sin", "que",
    "se", "su", "sus", "es", "son", "fue", "fueron", "y", "o", "e", "u",
    "como", "mas", "pero", "este", "esta", "estos", "estas", "ese", "esa",
    "hoy", "ayer", "nuevo", "nueva", "ahora", "tras", "ante", "desde", "hasta",
    "mar", "plata", "argentina",
}


@dataclass
class NewsItem:
    category: str
    source: str
    title: str
    summary: str
    link: str
    published_utc: str
    age_hours: float


def strip_html(text: str) -> str:
    if not text:
        return ""
    cleaned = html.unescape(TAG_RE.sub(" ", text))
    cleaned = WS_RE.sub(" ", cleaned).strip()
    return cleaned


def clean_google_news_title(title: str, source_name: str) -> str:
    """Strip trailing ' - Outlet Name' added by Google News RSS items."""
    cleaned = strip_html(title)
    if " - " in cleaned:
        parts = cleaned.rsplit(" - ", 1)
        if len(parts[1]) <= 45 and len(parts[0]) >= 20:
            cleaned = parts[0].strip()
    return cleaned


def normalize_for_dedup(title: str) -> str:
    text = unicodedata.normalize("NFKD", title.lower())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = PUNCT_RE.sub(" ", text)
    return WS_RE.sub(" ", text).strip()


def content_tokens(normalized_title: str) -> Set[str]:
    return {
        tok
        for tok in normalized_title.split()
        if len(tok) >= 3 and tok not in SPANISH_STOPWORDS
    }


def is_similar_headline(norm_a: str, tokens_a: Set[str], norm_b: str, tokens_b: Set[str]) -> bool:
    if norm_a == norm_b:
        return True
    if difflib.SequenceMatcher(None, norm_a, norm_b).ratio() >= 0.68:
        return True
    if tokens_a and tokens_b:
        intersection = len(tokens_a & tokens_b)
        smaller = min(len(tokens_a), len(tokens_b))
        union = len(tokens_a | tokens_b)
        if smaller >= 3 and (intersection / smaller) >= 0.65:
            return True
        if union > 0 and (intersection / union) >= 0.55:
            return True
    return False


def parse_entry_datetime(entry: Any) -> Optional[datetime]:
    """Extract UTC datetime from a feedparser entry."""
    for attr in ("published_parsed", "updated_parsed"):
        parsed = getattr(entry, attr, None) or entry.get(attr)
        if parsed:
            try:
                ts = calendar.timegm(parsed)
                return datetime.fromtimestamp(ts, tz=timezone.utc)
            except Exception:
                pass

    for attr in ("published", "updated", "pubDate"):
        raw = entry.get(attr)
        if raw:
            try:
                dt = parsedate_to_datetime(str(raw))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return dt.astimezone(timezone.utc)
            except Exception:
                pass
    return None


def fetch_feed_xml(url: str) -> Optional[str]:
    try:
        resp = requests.get(
            url,
            headers={
                "User-Agent": HTTP_USER_AGENT,
                "Accept": "application/rss+xml, application/xml, text/xml;q=0.9, */*;q=0.8",
            },
            timeout=HTTP_TIMEOUT_SECONDS,
        )
        resp.raise_for_status()
        return resp.text
    except Exception as exc:
        logger.warning("Error descargando RSS %s: %s", url, exc)
        return None


def parse_feed_items(
    xml_content: str,
    category: str,
    source: FeedSource,
    now_utc: datetime,
    max_age_hours: int = NEWS_MAX_AGE_HOURS,
) -> List[NewsItem]:
    """Parse RSS XML string and keep only articles within the last `max_age_hours`."""
    parsed = feedparser.parse(xml_content)
    cutoff = now_utc - timedelta(hours=max_age_hours)
    future_limit = now_utc + timedelta(hours=4)

    items: List[NewsItem] = []
    for entry in parsed.entries:
        raw_title = entry.get("title", "")
        title = (
            clean_google_news_title(raw_title, source.name)
            if source.is_google_news
            else strip_html(raw_title)
        )
        if not title or len(title) < 15:
            continue

        pub_dt = parse_entry_datetime(entry)
        if pub_dt is None:
            continue
        if pub_dt < cutoff or pub_dt > future_limit:
            continue

        raw_summary = entry.get("summary") or entry.get("description") or ""
        summary = strip_html(raw_summary)
        # Google News RSS descriptions often just echo the title + outlet name
        if source.is_google_news and (len(summary) <= len(title) + 35):
            summary = ""
        if len(summary) > 320:
            summary = summary[:317].rsplit(" ", 1)[0] + "..."

        link = str(entry.get("link") or "").strip()
        age_hours = max(0.0, round((now_utc - pub_dt).total_seconds() / 3600.0, 1))

        items.append(
            NewsItem(
                category=category,
                source=source.name,
                title=title,
                summary=summary,
                link=link,
                published_utc=pub_dt.isoformat(),
                age_hours=age_hours,
            )
        )

    items.sort(key=lambda item: item.age_hours)
    return items


def deduplicate_news(
    by_category: Dict[str, List[NewsItem]],
    limits: Optional[Dict[str, int]] = None,
) -> Dict[str, List[Dict[str, Any]]]:
    """Deduplicate headlines across all categories while balancing sources round-robin."""
    limits = limits or CATEGORY_LIMITS
    seen: List[Tuple[str, Set[str]]] = []
    result: Dict[str, List[Dict[str, Any]]] = {}

    for category, raw_items in by_category.items():
        # Group by source to interleave round-robin so every outlet gets fair coverage
        by_source: Dict[str, List[NewsItem]] = {}
        for item in raw_items:
            by_source.setdefault(item.source, []).append(item)

        for src_items in by_source.values():
            src_items.sort(key=lambda x: x.age_hours)

        interleaved: List[NewsItem] = []
        source_lists = list(by_source.values())
        idx = 0
        while True:
            added = False
            for src_items in source_lists:
                if idx < len(src_items):
                    interleaved.append(src_items[idx])
                    added = True
            if not added:
                break
            idx += 1

        kept: List[Dict[str, Any]] = []
        cap = limits.get(category, 8)
        for item in interleaved:
            norm = normalize_for_dedup(item.title)
            toks = content_tokens(norm)
            if any(is_similar_headline(norm, toks, s_norm, s_toks) for s_norm, s_toks in seen):
                continue
            seen.append((norm, toks))
            kept.append(asdict(item))
            if len(kept) >= cap:
                break

        result[category] = kept

    return result


def fetch_all_news(now_utc: Optional[datetime] = None) -> Dict[str, List[Dict[str, Any]]]:
    """Fetch, filter (last 30h), and deduplicate all configured RSS feeds."""
    now_utc = now_utc or datetime.now(timezone.utc)
    raw_by_category: Dict[str, List[NewsItem]] = {}

    for category, sources in RSS_FEEDS.items():
        category_items: List[NewsItem] = []
        for source in sources:
            xml_text = fetch_feed_xml(source.url)
            items: List[NewsItem] = []
            if xml_text:
                items = parse_feed_items(xml_text, category, source, now_utc)
            if not items and source.fallback_url:
                logger.info("Probando RSS alternativo para %s", source.name)
                fb_xml = fetch_feed_xml(source.fallback_url)
                if fb_xml:
                    fb_source = FeedSource(
                        name=source.name,
                        url=source.fallback_url,
                        is_google_news="news.google.com" in source.fallback_url,
                    )
                    items = parse_feed_items(fb_xml, category, fb_source, now_utc)
            logger.info("  [%s] %s: %d notas (<%dh)", category, source.name, len(items), NEWS_MAX_AGE_HOURS)
            category_items.extend(items)
        raw_by_category[category] = category_items

    deduped = deduplicate_news(raw_by_category)
    total = sum(len(v) for v in deduped.values())
    logger.info("Noticias verificadas y deduplicadas: %d en total", total)
    return deduped


def format_news_for_prompt(news_by_category: Dict[str, List[Dict[str, Any]]]) -> str:
    """Format curated news items as structured briefing text for Gemini (without outlet names)."""
    sections: List[str] = []
    for category, label in CATEGORY_LABELS.items():
        items = news_by_category.get(category, [])
        sections.append(f"=== {label.upper()} ({len(items)} noticias) ===")
        if not items:
            sections.append("(Sin noticias recientes disponibles en esta categoría)")
            continue
        for i, item in enumerate(items, start=1):
            summary_part = f" — {item['summary']}" if item.get("summary") else ""
            sections.append(
                f"{i}. [hace {item['age_hours']}h] {item['title']}{summary_part}"
            )
    return "\n".join(sections)
