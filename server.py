from __future__ import annotations

import argparse
from email.utils import parsedate_to_datetime
import json
import os
import re
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


ROOT = Path(__file__).resolve().parent
_db_env = os.environ.get("SIGNAL360_DB_PATH", "")
DB_PATH = Path(_db_env) if _db_env else ROOT / "signal360.sqlite3"

_ENV_TOKEN = os.environ.get("SIGNAL360_ADMIN_TOKEN", "")
_INSECURE_DEFAULT = not _ENV_TOKEN
ADMIN_TOKEN = _ENV_TOKEN or "dev-admin-token"

# Lock CORS to your deployed origin; leave empty only during local dev.
ALLOWED_ORIGIN = os.environ.get("SIGNAL360_ALLOWED_ORIGIN", "")

# Rate limiter — persisted to SQLite so restarts don't reset counters.
# Falls back to in-memory if the DB write fails (shouldn't happen, but safe).
_rate_lock = threading.Lock()
_refresh_lock = threading.Lock()
_scheduler_state: dict[str, Any] = {
    "enabled": False,
    "interval_seconds": 0,
    "last_started_at": None,
    "last_finished_at": None,
    "last_status": "Idle",
    "last_error": "",
}
RATE_LIMIT = 10  # max requests per IP per 60 seconds
MAX_STORY_AGE_HOURS = int(os.environ.get("SIGNAL360_MAX_STORY_AGE_HOURS", "24"))
PUBLIC_BASE_URL = os.environ.get("SIGNAL360_PUBLIC_BASE_URL", "https://signal360.local").rstrip("/")
DEFAULT_REFRESH_INTERVAL_SECONDS = int(os.environ.get("SIGNAL360_REFRESH_INTERVAL_SECONDS", "0"))

HTTP_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; Signal360MVP/0.1; +https://signal360.local/rss)",
    "Accept": "application/rss+xml, application/xml, text/xml, */*;q=0.8",
}

# ── Spam filter ────────────────────────────────────────────────────────────────
_SPAM_DOMAINS: frozenset[str] = frozenset({
    "stormlikes.com",
    "socialpros.io",
    "buzzoid.com",
    "followersup.com",
    "buyfollowers.io",
})

_SPAM_TITLE_PATTERNS: tuple[str, ...] = (
    "buy instagram",
    "buy youtube",
    "buy followers",
    "buy likes",
    "buy tiktok",
    "grow on instagram",
    "trusted websites to buy",
    "increase followers",
    "get more followers",
    "real instagram followers",
    "social media growth",
    "boost your followers",
)

_LOW_VALUE_TITLE_PATTERNS: tuple[str, ...] = (
    "quote of the day",
    "quote of the week",
    "horoscope",
    "daily horoscope",
    "numerology",
    "viral video",
    "video:",
    "video |",
    "watch |",
    "watch:",
    "photo gallery",
    "photos:",
    "pics:",
    "internet has a new",
    "cockroach janta",
    "oggy janta",
    "proverb of the day",
    "make this summer count",
)


def is_spam(title: str, url: str) -> bool:
    """Return True if this feed item looks like spam or SEO-farm content."""
    domain = urlparse(url).netloc.replace("www.", "").lower()
    if domain in _SPAM_DOMAINS:
        return True
    title_lower = title.lower()
    return any(pattern in title_lower for pattern in _SPAM_TITLE_PATTERNS)


def is_low_value_item(title: str, summary: str = "") -> bool:
    text = f"{title} {summary}".lower()
    if any(pattern in text for pattern in _LOW_VALUE_TITLE_PATTERNS):
        return True
    words = re.findall(r"[a-z0-9]+", title.lower())
    return len(words) <= 2


DEFAULT_FEEDS = [
    "https://www.thehindu.com/news/national/feeder/default.rss",
    "https://www.thehindu.com/business/feeder/default.rss",
    "https://www.thehindu.com/sport/feeder/default.rss",
    "https://www.thehindu.com/sci-tech/science/feeder/default.rss",
    "https://www.thehindu.com/sci-tech/technology/feeder/default.rss",
    "https://indianexpress.com/section/india/feed/",
    "https://indianexpress.com/section/business/feed/",
    "https://indianexpress.com/section/sports/feed/",
    "https://indianexpress.com/section/technology/feed/",
    "https://indianexpress.com/section/technology/science/feed/",
    "https://timesofindia.indiatimes.com/rssfeeds/-2128936835.cms",
    "https://timesofindia.indiatimes.com/rssfeeds/296589292.cms",
    "https://timesofindia.indiatimes.com/rssfeeds/4719148.cms",
    "https://timesofindia.indiatimes.com/rssfeeds/66949542.cms",
    "https://www.hindustantimes.com/feeds/rss/india-news/rssfeed.xml",
    "https://www.hindustantimes.com/feeds/rss/world-news/rssfeed.xml",
    "https://www.hindustantimes.com/feeds/rss/business/rssfeed.xml",
    "https://www.hindustantimes.com/feeds/rss/sports/rssfeed.xml",
    "https://www.hindustantimes.com/feeds/rss/technology/rssfeed.xml",
    "https://www.livemint.com/rss/news",
    "https://www.livemint.com/rss/market",
    "https://www.livemint.com/rss/companies",
    "https://www.livemint.com/rss/sports",
    "https://www.livemint.com/rss/technology",
    "https://economictimes.indiatimes.com/rssfeedsdefault.cms",
    "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms",
    "https://economictimes.indiatimes.com/industry/rssfeeds/13352306.cms",
    "https://feeds.bbci.co.uk/news/world/rss.xml",
    "https://feeds.bbci.co.uk/news/science_and_environment/rss.xml",
    "https://feeds.bbci.co.uk/news/technology/rss.xml",
    "https://feeds.bbci.co.uk/sport/rss.xml",
    "https://www.aljazeera.com/xml/rss/all.xml",
    "https://feeds.feedburner.com/ndtvnews-india-news",
    "https://feeds.feedburner.com/ndtvnews-world-news",
    "https://feeds.feedburner.com/ndtvprofit-latest",
    "https://feeds.feedburner.com/gadgets360-latest",
    "https://feeds.feedburner.com/ndtvnews-top-stories",
    "https://www.indiatoday.in/rss/1206514",
    "https://www.indiatoday.in/rss/1206513",
    "https://www.indiatoday.in/rss/1206577",
    "https://www.indiatoday.in/rss/1206550",
    "https://feeds.feedburner.com/ndtvsports-latest",
    "https://www.espncricinfo.com/rss/content/story/feeds/0.xml",
]

FEED_PROFILES = {
    "https://www.thehindu.com/news/national/feeder/default.rss": {
        "publisher": "The Hindu",
        "region": "India",
        "default_topic": "General",
    },
    "https://www.thehindu.com/business/feeder/default.rss": {
        "publisher": "The Hindu",
        "region": "India",
        "default_topic": "Business",
    },
    "https://www.thehindu.com/sport/feeder/default.rss": {
        "publisher": "The Hindu",
        "region": "India",
        "default_topic": "Sports",
    },
    "https://www.thehindu.com/sci-tech/science/feeder/default.rss": {
        "publisher": "The Hindu",
        "region": "India",
        "default_topic": "Science",
    },
    "https://www.thehindu.com/sci-tech/technology/feeder/default.rss": {
        "publisher": "The Hindu",
        "region": "India",
        "default_topic": "Technology",
    },
    "https://indianexpress.com/section/india/feed/": {
        "publisher": "Indian Express",
        "region": "India",
        "default_topic": "General",
    },
    "https://indianexpress.com/section/business/feed/": {
        "publisher": "Indian Express",
        "region": "India",
        "default_topic": "Business",
    },
    "https://indianexpress.com/section/sports/feed/": {
        "publisher": "Indian Express",
        "region": "India",
        "default_topic": "Sports",
    },
    "https://indianexpress.com/section/technology/feed/": {
        "publisher": "Indian Express",
        "region": "India",
        "default_topic": "Technology",
    },
    "https://indianexpress.com/section/technology/science/feed/": {
        "publisher": "Indian Express",
        "region": "India",
        "default_topic": "Science",
    },
    "https://timesofindia.indiatimes.com/rssfeeds/-2128936835.cms": {
        "publisher": "Times of India",
        "region": "India",
        "default_topic": "General",
    },
    "https://timesofindia.indiatimes.com/rssfeeds/296589292.cms": {
        "publisher": "Times of India",
        "region": "Global",
        "default_topic": "World",
    },
    "https://timesofindia.indiatimes.com/rssfeeds/4719148.cms": {
        "publisher": "Times of India",
        "region": "India",
        "default_topic": "Sports",
    },
    "https://timesofindia.indiatimes.com/rssfeeds/66949542.cms": {
        "publisher": "Times of India",
        "region": "India",
        "default_topic": "Technology",
    },
    "https://www.hindustantimes.com/feeds/rss/india-news/rssfeed.xml": {
        "publisher": "Hindustan Times",
        "region": "India",
        "default_topic": "General",
    },
    "https://www.hindustantimes.com/feeds/rss/world-news/rssfeed.xml": {
        "publisher": "Hindustan Times",
        "region": "Global",
        "default_topic": "World",
    },
    "https://www.hindustantimes.com/feeds/rss/business/rssfeed.xml": {
        "publisher": "Hindustan Times",
        "region": "India",
        "default_topic": "Business",
    },
    "https://www.hindustantimes.com/feeds/rss/sports/rssfeed.xml": {
        "publisher": "Hindustan Times",
        "region": "India",
        "default_topic": "Sports",
    },
    "https://www.hindustantimes.com/feeds/rss/technology/rssfeed.xml": {
        "publisher": "Hindustan Times",
        "region": "India",
        "default_topic": "Technology",
    },
    "https://www.livemint.com/rss/news": {
        "publisher": "Mint",
        "region": "India",
        "default_topic": "Business",
    },
    "https://www.livemint.com/rss/market": {
        "publisher": "Mint",
        "region": "India",
        "default_topic": "Business",
    },
    "https://www.livemint.com/rss/companies": {
        "publisher": "Mint",
        "region": "India",
        "default_topic": "Business",
    },
    "https://www.livemint.com/rss/sports": {
        "publisher": "Mint",
        "region": "India",
        "default_topic": "Sports",
    },
    "https://www.livemint.com/rss/technology": {
        "publisher": "Mint",
        "region": "India",
        "default_topic": "Technology",
    },
    "https://economictimes.indiatimes.com/rssfeedsdefault.cms": {
        "publisher": "Economic Times",
        "region": "India",
        "default_topic": "Business",
    },
    "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms": {
        "publisher": "Economic Times",
        "region": "India",
        "default_topic": "Business",
    },
    "https://economictimes.indiatimes.com/industry/rssfeeds/13352306.cms": {
        "publisher": "Economic Times",
        "region": "India",
        "default_topic": "Business",
    },
    "https://feeds.bbci.co.uk/news/world/rss.xml": {
        "publisher": "BBC",
        "region": "Global",
        "default_topic": "World",
    },
    "https://feeds.bbci.co.uk/news/science_and_environment/rss.xml": {
        "publisher": "BBC",
        "region": "Global",
        "default_topic": "Science",
    },
    "https://feeds.bbci.co.uk/news/technology/rss.xml": {
        "publisher": "BBC",
        "region": "Global",
        "default_topic": "Technology",
    },
    "https://feeds.bbci.co.uk/sport/rss.xml": {
        "publisher": "BBC Sport",
        "region": "Global",
        "default_topic": "Sports",
    },
    "https://www.aljazeera.com/xml/rss/all.xml": {
        "publisher": "Al Jazeera",
        "region": "Global",
        "default_topic": "World",
    },
    "https://feeds.feedburner.com/ndtvnews-india-news": {
        "publisher": "NDTV",
        "region": "India",
        "default_topic": "General",
    },
    "https://feeds.feedburner.com/ndtvnews-world-news": {
        "publisher": "NDTV",
        "region": "Global",
        "default_topic": "World",
    },
    "https://feeds.feedburner.com/ndtvprofit-latest": {
        "publisher": "NDTV Profit",
        "region": "India",
        "default_topic": "Business",
    },
    "https://feeds.feedburner.com/gadgets360-latest": {
        "publisher": "Gadgets 360",
        "region": "India",
        "default_topic": "Technology",
    },
    "https://feeds.feedburner.com/ndtvnews-top-stories": {
        "publisher": "NDTV",
        "region": "India",
        "default_topic": "General",
    },
    "https://www.indiatoday.in/rss/1206514": {
        "publisher": "India Today",
        "region": "India",
        "default_topic": "General",
    },
    "https://www.indiatoday.in/rss/1206513": {
        "publisher": "India Today",
        "region": "Global",
        "default_topic": "World",
    },
    "https://www.indiatoday.in/rss/1206577": {
        "publisher": "India Today",
        "region": "India",
        "default_topic": "Business",
    },
    "https://www.indiatoday.in/rss/1206550": {
        "publisher": "India Today",
        "region": "India",
        "default_topic": "Sports",
    },
    "https://www.business-standard.com/rss/india-news-216.rss": {
        "publisher": "Business Standard",
        "region": "India",
        "default_topic": "General",
    },
    "https://www.business-standard.com/rss/world-news-221.rss": {
        "publisher": "Business Standard",
        "region": "Global",
        "default_topic": "World",
    },
    "https://www.business-standard.com/rss/economy/news-10201.rss": {
        "publisher": "Business Standard",
        "region": "India",
        "default_topic": "Business",
    },
    "https://www.business-standard.com/rss/markets-106.rss": {
        "publisher": "Business Standard",
        "region": "India",
        "default_topic": "Business",
    },
    "https://www.business-standard.com/rss/companies/news-10101.rss": {
        "publisher": "Business Standard",
        "region": "India",
        "default_topic": "Business",
    },
    "https://www.business-standard.com/rss/technology/tech-news-10817.rss": {
        "publisher": "Business Standard",
        "region": "India",
        "default_topic": "Technology",
    },
    "https://www.business-standard.com/rss/cricket-193.rss": {
        "publisher": "Business Standard",
        "region": "India",
        "default_topic": "Sports",
    },
    "https://feeds.feedburner.com/ndtvsports-latest": {
        "publisher": "NDTV Sports",
        "region": "India",
        "default_topic": "Sports",
    },
    "https://www.espncricinfo.com/rss/content/story/feeds/0.xml": {
        "publisher": "ESPNcricinfo",
        "region": "Global",
        "default_topic": "Sports",
    },
}

PUBLISHER_DEFAULT_TOPICS = {
    "BBC Sport": "Sports",
    "NDTV Sports": "Sports",
    "ESPNcricinfo": "Sports",
    "Gadgets 360": "Technology",
    "NDTV Profit": "Business",
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def parse_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    text = value.strip()
    if not text:
        return None
    try:
        dt = parsedate_to_datetime(text)
    except (TypeError, ValueError):
        try:
            dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def age_label(dt: datetime | None) -> str:
    if not dt:
        return "time unknown"
    seconds = max(0, int((datetime.now(timezone.utc) - dt).total_seconds()))
    minutes = seconds // 60
    if minutes < 1:
        return "just now"
    if minutes < 60:
        return f"{minutes}m ago"
    hours = minutes // 60
    if hours < 48:
        return f"{hours}h ago"
    days = hours // 24
    return f"{days}d ago"


def summary_fallback(headline: str) -> str:
    clean = re.sub(r"\s+", " ", headline).strip()
    if not clean:
        return "Summary draft pending editor review."
    return clean


def is_fresh_published_at(value: str | None) -> bool:
    dt = parse_datetime(value)
    if not dt:
        return False
    max_age_seconds = MAX_STORY_AGE_HOURS * 60 * 60
    age_seconds = (datetime.now(timezone.utc) - dt).total_seconds()
    return 0 <= age_seconds <= max_age_seconds


def fresh_story_where_clause() -> tuple[str, str]:
    cutoff = datetime.now(timezone.utc).timestamp() - (MAX_STORY_AGE_HOURS * 60 * 60)
    cutoff_iso = datetime.fromtimestamp(cutoff, timezone.utc).isoformat(timespec="seconds")
    return "created_at >= ?", cutoff_iso


def is_rate_limited(ip: str) -> bool:
    """Return True when an IP exceeds RATE_LIMIT public write requests per 60 s.

    Counts are persisted in SQLite so container restarts don't reset the window.
    """
    now_unix = time.time()
    cutoff_unix = now_unix - 60.0
    with _rate_lock:
        try:
            conn = connect()
            conn.execute(
                "INSERT INTO rate_limit_log (ip, ts) VALUES (?, ?)",
                (ip, now_unix),
            )
            count = conn.execute(
                "SELECT COUNT(*) FROM rate_limit_log WHERE ip=? AND ts>?",
                (ip, cutoff_unix),
            ).fetchone()[0]
            conn.commit()
            conn.close()
            return count > RATE_LIMIT
        except Exception:
            # DB unavailable — fail open (allow the request)
            return False


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with connect() as conn:
        conn.executescript(
            """
            create table if not exists stories (
              id text primary key,
              status text not null default 'Developing',
              topic text not null default 'General',
              region text not null default 'India',
              risk text not null default 'Low',
              headline text not null,
              summary text not null default '',
              sources integer not null default 1,
              updated text not null,
              credibility text not null default 'Single source',
              queue text not null default 'Needs editor review',
              brief text not null default '',
              why text not null default '',
              created_at text not null,
              approved_at text
            );

            create table if not exists source_items (
              id integer primary key autoincrement,
              story_id text not null,
              publisher text not null,
              source_type text not null default 'Publisher',
              url text not null unique,
              headline text not null,
              snippet text not null default '',
              published_at text,
              angle_label text not null default 'Source coverage',
              created_at text not null,
              foreign key(story_id) references stories(id)
            );

            create table if not exists timeline_events (
              id integer primary key autoincrement,
              story_id text not null,
              occurred_at text not null,
              event_summary text not null,
              source_item_id integer,
              foreign key(story_id) references stories(id),
              foreign key(source_item_id) references source_items(id)
            );

            create table if not exists editorial_reviews (
              id integer primary key autoincrement,
              story_id text not null,
              decision text not null,
              notes text not null default '',
              reviewer text not null default 'editor',
              reviewed_at text not null,
              foreign key(story_id) references stories(id)
            );

            create table if not exists correction_requests (
              id integer primary key autoincrement,
              story_id text,
              requester_email text not null default '',
              issue text not null,
              evidence_url text not null default '',
              status text not null default 'Open',
              created_at text not null,
              resolved_at text
            );

            create table if not exists grievance_requests (
              id integer primary key autoincrement,
              request_type text not null,
              requester_name text not null default '',
              requester_email text not null default '',
              related_url text not null default '',
              details text not null,
              status text not null default 'Open',
              assigned_to text not null default 'Grievance Officer',
              created_at text not null,
              resolved_at text
            );

            create table if not exists source_health (
              id integer primary key autoincrement,
              url text not null,
              status text not null,
              http_status integer,
              latency_ms integer,
              error text not null default '',
              checked_at text not null
            );

            create table if not exists source_registry (
              url text primary key,
              publisher text not null default '',
              source_type text not null default 'Publisher',
              region text not null default 'India',
              default_topic text not null default 'General',
              reliability_score integer not null default 70,
              status text not null default 'ACTIVE',
              last_status text not null default 'Unknown',
              last_checked_at text,
              last_error text not null default '',
              updated_at text not null
            );

            create table if not exists refresh_runs (
              id integer primary key autoincrement,
              started_at text not null,
              finished_at text not null,
              status text not null,
              quality_score integer not null default 0,
              summary_json text not null default '{}'
            );

            create table if not exists rate_limit_log (
              id integer primary key autoincrement,
              ip text not null,
              ts real not null
            );
            create index if not exists idx_rate_limit_ip_ts on rate_limit_log (ip, ts);
            """
        )
        # Prune rate log entries older than 60 s on startup to keep the table small.
        conn.execute("DELETE FROM rate_limit_log WHERE ts < ?", (time.time() - 60.0,))
        _ensure_fts(conn)
        ensure_column(conn, "stories", "classification_reason", "text not null default ''")
        ensure_column(conn, "stories", "cluster_confidence", "text not null default 'single'")
        ensure_column(conn, "stories", "editor_note", "text not null default ''")
        ensure_column(conn, "stories", "correction_note", "text not null default ''")
        ensure_column(conn, "stories", "low_value", "integer not null default 0")
        ensure_column(conn, "stories", "location_override", "text not null default ''")
        ensure_column(conn, "stories", "story_quality_score", "integer not null default 50")
        ensure_column(conn, "stories", "story_quality_reason", "text not null default ''")
        sync_source_registry(conn)


def ensure_column(conn: sqlite3.Connection, table: str, column: str, definition: str) -> None:
    columns = {row["name"] for row in conn.execute(f"pragma table_info({table})").fetchall()}
    if column not in columns:
        conn.execute(f"alter table {table} add column {column} {definition}")


def _ensure_fts(conn: sqlite3.Connection) -> None:
    """Create the FTS5 virtual table and sync triggers if they don't exist."""
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "stories_fts" not in tables:
        conn.executescript("""
            CREATE VIRTUAL TABLE stories_fts USING fts5(
                id UNINDEXED,
                headline,
                summary,
                topic UNINDEXED,
                region UNINDEXED,
                content='stories',
                content_rowid='rowid'
            );

            -- Keep FTS in sync with the stories table.
            CREATE TRIGGER stories_fts_insert AFTER INSERT ON stories BEGIN
                INSERT INTO stories_fts(rowid, id, headline, summary, topic, region)
                VALUES (new.rowid, new.id, new.headline, new.summary, new.topic, new.region);
            END;
            CREATE TRIGGER stories_fts_delete AFTER DELETE ON stories BEGIN
                INSERT INTO stories_fts(stories_fts, rowid, id, headline, summary, topic, region)
                VALUES ('delete', old.rowid, old.id, old.headline, old.summary, old.topic, old.region);
            END;
            CREATE TRIGGER stories_fts_update AFTER UPDATE ON stories BEGIN
                INSERT INTO stories_fts(stories_fts, rowid, id, headline, summary, topic, region)
                VALUES ('delete', old.rowid, old.id, old.headline, old.summary, old.topic, old.region);
                INSERT INTO stories_fts(rowid, id, headline, summary, topic, region)
                VALUES (new.rowid, new.id, new.headline, new.summary, new.topic, new.region);
            END;
        """)
        # Populate FTS from existing rows.
        conn.execute("""
            INSERT INTO stories_fts(rowid, id, headline, summary, topic, region)
            SELECT rowid, id, headline, summary, topic, region FROM stories
        """)


def source_reliability_score(profile: dict[str, str]) -> int:
    publisher = profile.get("publisher", "")
    if publisher in {"BBC", "BBC Sport", "The Hindu", "Indian Express", "Economic Times", "Mint"}:
        return 85
    if publisher in {"Hindustan Times", "Times of India", "NDTV", "India Today", "Al Jazeera", "ESPNcricinfo"}:
        return 80
    return 70


def sync_source_registry(conn: sqlite3.Connection) -> None:
    now = utc_now()
    for url, profile in FEED_PROFILES.items():
        status = "ACTIVE" if url in DEFAULT_FEEDS else "PAUSED"
        conn.execute(
            """
            insert into source_registry
            (url, publisher, source_type, region, default_topic, reliability_score, status, updated_at)
            values (?, ?, 'Publisher', ?, ?, ?, ?, ?)
            on conflict(url) do update set
              publisher = excluded.publisher,
              region = excluded.region,
              default_topic = excluded.default_topic,
              reliability_score = excluded.reliability_score,
              status = case
                when source_registry.status in ('ACTIVE', 'PAUSED') then source_registry.status
                else excluded.status
              end,
              updated_at = excluded.updated_at
            """,
            (
                url,
                str(profile.get("publisher", "")),
                str(profile.get("region", "India")),
                str(profile.get("default_topic", "General")),
                source_reliability_score(profile),
                status,
                now,
            ),
        )


def active_feed_urls() -> list[str]:
    init_db()
    with connect() as conn:
        rows = conn.execute(
            "select url from source_registry where status = 'ACTIVE' order by publisher, url"
        ).fetchall()
        return [row["url"] for row in rows] or list(DEFAULT_FEEDS)


def update_source_registry_health(
    conn: sqlite3.Connection,
    url: str,
    status: str,
    error: str = "",
    checked_at: str | None = None,
) -> None:
    conn.execute(
        """
        update source_registry
        set last_status = ?, last_checked_at = ?, last_error = ?, updated_at = ?
        where url = ?
        """,
        (status, checked_at or utc_now(), error[:300], utc_now(), url),
    )


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:80] or "story"


TITLE_STOP_WORDS = {
    "the",
    "and",
    "for",
    "with",
    "from",
    "that",
    "this",
    "after",
    "over",
    "into",
    "amid",
    "says",
    "said",
    "india",
    "indian",
    "news",
    "latest",
    "live",
    "update",
    "updates",
    "report",
    "reports",
    "watch",
    "video",
    "what",
    "why",
    "how",
    "will",
    "new",
    "today",
}

GENERIC_ENTITY_TERMS = {
    "Court",
    "Govt",
    "Government",
    "India",
    "Indian",
    "News",
    "Update",
    "Latest",
    "Live",
    "World",
    "Election",
    "Elections",
    "Police",
    "Minister",
    "Chief",
}


def normalize_title(title: str) -> set[str]:
    text = re.sub(r"&[a-z]+;", " ", title.lower())
    words = re.findall(r"[a-z0-9]+", title.lower())
    return {word for word in words if len(word) > 3 and word not in TITLE_STOP_WORDS}


def title_entities(text: str) -> set[str]:
    entities: set[str] = set()
    for phrase in re.findall(r"\b(?:[A-Z][A-Za-z0-9&'.-]+(?:\s+|$)){1,4}", text):
        clean = re.sub(r"\s+", " ", phrase).strip(" -:;,.!?\"'")
        if not clean or clean in GENERIC_ENTITY_TERMS:
            continue
        words = clean.split()
        if len(words) == 1 and (len(clean) < 4 or clean in GENERIC_ENTITY_TERMS):
            continue
        entities.add(clean.lower())
    for acronym in re.findall(r"\b[A-Z]{2,}\b", text):
        if acronym not in GENERIC_ENTITY_TERMS:
            entities.add(acronym.lower())
    return entities


def story_similarity(left: str, right: str) -> float:
    a = normalize_title(left)
    b = normalize_title(right)
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def entity_similarity(left: str, right: str) -> float:
    a = title_entities(left)
    b = title_entities(right)
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def topics_compatible(left_topic: str, right_topic: str) -> bool:
    if not left_topic or not right_topic or left_topic == right_topic:
        return True
    if "General" in {left_topic, right_topic}:
        return True
    return {left_topic, right_topic} in (
        {"World", "Science"},
        {"World", "Policy"},
        {"Business", "Technology"},
    )


def has_sensitive_terms(text: str) -> bool:
    return bool(
        re.search(
            r"\b(court|police|cbi|death|murder|rape|communal|religious|quran|election|minister|cabinet|defence|terror|suicide)\b",
            text.lower(),
        )
    )


def should_cluster(
    left_title: str,
    right_title: str,
    left_topic: str,
    right_topic: str,
    left_summary: str = "",
    right_summary: str = "",
) -> bool:
    if not topics_compatible(left_topic, right_topic):
        return False
    left_text = f"{left_title} {left_summary}"
    right_text = f"{right_title} {right_summary}"
    token_score = story_similarity(left_text, right_text)
    entity_score = entity_similarity(left_text, right_text)
    left_entities = title_entities(left_text)
    right_entities = title_entities(right_text)
    shared_entities = left_entities & right_entities
    sensitive = has_sensitive_terms(left_text) or has_sensitive_terms(right_text)
    high_confidence = token_score >= 0.44 or (entity_score >= 0.5 and token_score >= 0.22) or (
        len(shared_entities) >= 2 and token_score >= 0.2
    )
    if sensitive:
        return high_confidence
    if token_score >= 0.44:
        return True
    if entity_score >= 0.5 and token_score >= 0.18:
        return True
    if len(shared_entities) >= 2 and token_score >= 0.16:
        return True
    if len(shared_entities) >= 1 and token_score >= 0.21 and left_topic != "General" and right_topic != "General":
        return True
    if len(shared_entities) >= 1 and token_score >= 0.28 and "General" in {left_topic, right_topic}:
        return True
    return False


def cluster_confidence(
    left_title: str,
    right_title: str,
    left_topic: str,
    right_topic: str,
    left_summary: str = "",
    right_summary: str = "",
) -> str:
    if not should_cluster(left_title, right_title, left_topic, right_topic, left_summary, right_summary):
        return "none"
    left_text = f"{left_title} {left_summary}"
    right_text = f"{right_title} {right_summary}"
    token_score = story_similarity(left_text, right_text)
    entity_score = entity_similarity(left_text, right_text)
    shared_entities = title_entities(left_text) & title_entities(right_text)
    if token_score >= 0.44 or (entity_score >= 0.5 and token_score >= 0.22) or len(shared_entities) >= 2:
        return "high"
    return "medium"


def keyword_match(text: str, needles: tuple[str, ...]) -> bool:
    for needle in needles:
        if " " in needle:
            if needle in text:
                return True
        elif re.search(rf"\b{re.escape(needle)}\b", text):
            return True
    return False


LOCATION_KEYWORDS: dict[str, tuple[str, ...]] = {
    "Andhra Pradesh": ("andhra pradesh", "a.p.", "vijayawada", "visakhapatnam", "vizag", "amaravati", "guntur", "tirupati"),
    "Arunachal Pradesh": ("arunachal pradesh", "itanagar", "tawang"),
    "Assam": ("assam", "guwahati", "dispur", "dibrugarh", "silchar"),
    "Bihar": ("bihar", "patna", "gaya", "bhagalpur", "muzaffarpur"),
    "Chhattisgarh": ("chhattisgarh", "raipur", "bilaspur", "durg"),
    "Maharashtra": ("maharashtra", "mumbai", "pune", "nagpur", "nashik", "thane"),
    "Goa": ("goa", "panaji", "margao", "vasco"),
    "Gujarat": ("gujarat", "ahmedabad", "surat", "vadodara", "gandhinagar", "rajkot"),
    "Haryana": ("haryana", "faridabad", "gurugram", "gurgaon", "hisar", "panipat"),
    "Himachal Pradesh": ("himachal pradesh", "himachal", "shimla", "dharamshala", "manali"),
    "Jharkhand": ("jharkhand", "ranchi", "jamshedpur", "dhanbad", "saranda"),
    "Karnataka": ("karnataka", "bengaluru", "bangalore", "mysuru", "mangaluru"),
    "Kerala": ("kerala", "kochi", "thiruvananthapuram", "kozhikode"),
    "Madhya Pradesh": ("madhya pradesh", "m.p.", "bhopal", "indore", "gwalior", "jabalpur"),
    "Maharashtra": ("maharashtra", "mumbai", "pune", "nagpur", "nashik", "thane"),
    "Manipur": ("manipur", "imphal"),
    "Meghalaya": ("meghalaya", "shillong"),
    "Mizoram": ("mizoram", "aizawl"),
    "Nagaland": ("nagaland", "kohima", "dimapur"),
    "Odisha": ("odisha", "orissa", "bhubaneswar", "cuttack", "puri", "rourkela"),
    "Punjab": ("punjab", "amritsar", "ludhiana", "jalandhar", "patiala"),
    "Rajasthan": ("rajasthan", "jaipur", "udaipur", "jodhpur"),
    "Sikkim": ("sikkim", "gangtok"),
    "Tamil Nadu": ("tamil nadu", "t.n.", "chennai", "coimbatore", "madurai", "tiruchirappalli", "trichy", "salem"),
    "Telangana": ("telangana", "hyderabad", "warangal", "karimnagar"),
    "Tripura": ("tripura", "agartala"),
    "Uttar Pradesh": ("uttar pradesh", "u.p.", "lucknow", "varanasi", "kanpur", "prayagraj", "ayodhya", "agra", "meerut"),
    "Uttarakhand": ("uttarakhand", "dehradun", "haridwar", "nainital"),
    "West Bengal": ("west bengal", "kolkata", "howrah", "siliguri", "darjeeling"),
    "Andaman & Nicobar Islands": ("andaman", "nicobar", "port blair"),
    "Chandigarh": ("chandigarh",),
    "Dadra & Nagar Haveli and Daman & Diu": ("dadra", "nagar haveli", "daman", "diu", "silvassa"),
    "Delhi NCR": ("delhi", "new delhi", "ncr", "noida", "gurugram", "gurgaon", "ghaziabad", "faridabad"),
    "Jammu & Kashmir": ("jammu and kashmir", "jammu & kashmir", "j&k", "jammu", "kashmir", "srinagar"),
    "Ladakh": ("ladakh", "leh", "kargil"),
    "Lakshadweep": ("lakshadweep", "kavaratti"),
    "Puducherry": ("puducherry", "pondicherry", "karaikal", "yanam", "mahe"),
}

ALL_INDIAN_LOCATIONS: tuple[str, ...] = tuple(LOCATION_KEYWORDS.keys())


def infer_location(title: str, summary: str, region: str) -> str:
    text = f"{title} {summary}".lower()
    normalized_text = f" {re.sub(r'[^a-z0-9]+', ' ', text)} "
    for location, needles in LOCATION_KEYWORDS.items():
        for needle in needles:
            normalized_needle = f" {re.sub(r'[^a-z0-9]+', ' ', needle.lower()).strip()} "
            if normalized_needle.strip() and normalized_needle in normalized_text:
                return location
        if keyword_match(text, needles):
            return location
    return "Global" if region == "Global" else "India"


TOPIC_RULES: dict[str, dict[str, Any]] = {
    "Policy": {
        "priority": ("cbi probe", "cbi inquiry", "murder", "death case", "court", "judge", "judges", "bail", "uapa", "fir", "accused", "arrested", "arrest", "police", "lawyer", "cctv", "death threats", "slaughter curb", "communal", "religious", "quran", "eid", "cow slaughter", "government notice", "law enforcement", "rti act", "right to information", "tax exemption", "tax exemptions", "cabinet", "minister", "ministers", "chief minister", "government", "election", "poll", "polls", "assembly", "parliament", "rajya sabha", "lok sabha", "centre to sc", "governor", "bjp", "opposition", "ngt", "compensation claim", "cm vijay", "pm modi", "cyprus president", "bilateral ties", "nta", "neet", "cbse", "aibe", "admit card", "parliamentary panel", "health ministry", "union health ministry", "pmo", "portal glitch"),
        "weighted": (("policy", 4), ("minister", 4), ("government", 4), ("bill", 4), ("regulation", 4), ("court", 5), ("hc", 4), ("judge", 5), ("supreme", 5), ("election", 5), ("poll", 5), ("parliament", 5), ("cabinet", 5), ("bail", 4), ("police", 3), ("law", 3), ("centre", 2), ("governor", 4), ("bjp", 3), ("nta", 4), ("neet", 4), ("cbse", 4), ("aibe", 4), ("admit card", 4), ("pmo", 3), ("ministry", 3)),
        "negative": (),
        "risk": "Medium",
    },
    "Business": {
        "priority": ("h-1b", "h1-b", "visa holder", "layoff", "layoffs", "job loss", "employment", "workers begin voting", "pay deal", "overpaid ceo", "chief executives", "evs and hybrids", "new vehicles", "auto sales", "business schools", "invest rs", "partnership", "delivery draws praise", "health insurance", "premium growth", "oil supply crisis"),
        "weighted": (("rbi", 5), ("market", 3), ("markets", 3), ("stock", 4), ("stocks", 4), ("nifty", 5), ("sensex", 5), ("bank", 3), ("banking", 4), ("inflation", 4), ("rupee", 4), ("oil", 3), ("crude", 4), ("trade", 3), ("tariff", 4), ("tax", 3), ("msme", 4), ("ipo", 5), ("profit", 4), ("revenue", 4), ("exports", 4), ("imports", 4), ("gdp", 5), ("economy", 4), ("finance", 4), ("sebi", 5), ("ceo", 3), ("invest", 3), ("investment", 4), ("partnership", 4), ("retail", 2), ("premium", 2), ("insurance", 4), ("vehicle", 3), ("vehicles", 3), ("ev", 3), ("hybrid", 3), ("honda", 4), ("tata motors", 5), ("flipkart", 4), ("walmart", 4), ("greenline", 4)),
        "negative": ("court", "police", "arrest", "murder", "death case", "rti act"),
        "risk": "Low",
    },
    "Alerts": {
        "priority": ("heatwave", "weather", "rain", "monsoon", "cyclone", "earthquake", "flood", "imd", "red alert", "orange alert", "landslide"),
        "weighted": (("weather", 4), ("rain", 3), ("cyclone", 5), ("earthquake", 5), ("flood", 5), ("imd", 5), ("monsoon", 4), ("heatwave", 5), ("disaster", 4), ("landslide", 5)),
        "negative": ("fossil", "fossils", "biblical flood"),
        "risk": "High",
    },
    "Science": {
        "priority": ("fossil", "fossils", "dinosaur", "asteroid", "space", "nasa", "isro", "scientist", "scientists", "genome", "quantum", "syphilis", "gonorrhoea", "infant mortality", " imr ", "hidden cave", "ancient art"),
        "weighted": (("science", 5), ("scientist", 5), ("research", 4), ("study", 2), ("space", 4), ("isro", 5), ("nasa", 5), ("climate", 4), ("planet", 4), ("moon", 4), ("mars", 4), ("asteroid", 5), ("physics", 5), ("biology", 5), ("genome", 5), ("vaccine", 4), ("disease", 3), ("environment", 3), ("ebola", 5), ("virus", 4), ("outbreak", 3), ("fossil", 5), ("infants", 3), ("survival", 2), ("cave", 3), ("ancient", 2)),
        "negative": (),
        "risk": "Medium",
    },
    "Technology": {
        "priority": ("smartphone", "android", "iphone", "app store", "app submissions", "gemini", "oppo", "xiaomi", "hmd", "apple watch", "airpods", "chipset", "geekbench", "smartwatch", "smartwatches", "heart rate sensors", "gaming phone", "larger tablets", "lenovo", "ai executive order", "ai agents", "openai", "chatgpt", "anthropic", "microsoft's ai chips", "ai chips"),
        "weighted": (("artificial intelligence", 5), ("generative ai", 5), ("ai model", 5), ("ai tool", 5), ("ai", 4), ("semiconductor", 5), ("software", 4), ("cyber", 5), ("openai", 5), ("chatgpt", 5), ("anthropic", 5), ("google", 2), ("meta", 2), ("tiktok", 2), ("iphone", 5), ("android", 5), ("app", 3), ("apps", 3), ("gadget", 4), ("gadgets", 4), ("smartphone", 5), ("smartwatch", 5), ("tablet", 4), ("tablets", 4), ("chip", 4), ("chipset", 5), ("privacy", 2), ("encryption", 4)),
        "negative": ("police", "court", "cbi", "death", "election", "minister", "layoff", "h-1b"),
        "risk": "Medium",
    },
    "Sports": {
        "priority": ("bcci", "ipl", "cricket", "cricketer", "srh", "rcb", "kkr", "dc clash", "delhi capitals", "kolkata knight riders", "fifa", "world cup", "tennis", "nascar", "formula 1", "football", "match", "squad", "playoff", "play-offs", "points tally", "pga", "marathon", "head coach", "man city", "manchester united", "messi", "real madrid", "east bengal", "climbers", "everest"),
        "weighted": (("sport", 3), ("sports", 3), ("cricket", 5), ("cricketer", 5), ("ipl", 5), ("srh", 5), ("rcb", 5), ("kkr", 5), ("delhi capitals", 5), ("test match", 4), ("odi", 4), ("t20", 4), ("football", 5), ("fifa", 5), ("tennis", 5), ("badminton", 5), ("hockey", 5), ("kabaddi", 5), ("nascar", 5), ("racing", 4), ("athlete", 4), ("coach", 3), ("league", 3), ("final", 2), ("playoff", 4), ("pga", 5), ("marathon", 4), ("stadia", 3), ("fans", 2), ("messi", 5), ("real madrid", 5), ("everest", 4)),
        "negative": ("rti act", "tax exemption", "court"),
        "risk": "Low",
    },
    "World": {
        "priority": ("quad", "west asia", "pak, bangladesh", "italy pm", "sweden pm", "uae president"),
        "weighted": (("us", 2), ("china", 4), ("russia", 4), ("ukraine", 5), ("iran", 5), ("israel", 5), ("gaza", 5), ("lebanon", 5), ("kenya", 4), ("spain", 4), ("maldives", 4), ("greenland", 5), ("middle east", 5), ("global", 2), ("europe", 4), ("taiwan", 5), ("trump", 3), ("envoy", 2), ("cyprus", 3), ("italy", 2), ("sweden", 2), ("uae", 2)),
        "negative": ("iphone", "android", "oppo", "xiaomi", "smartphone", "chipset"),
        "risk": "Medium",
    },
}


def classify_story(title: str, summary: str, default_topic: str = "General") -> dict[str, Any]:
    text = f"{title} {summary}".lower()
    headline = title.lower()
    for topic, config in TOPIC_RULES.items():
        priority = tuple(config["priority"])
        negative = tuple(config["negative"])
        priority_text = headline if topic == "Alerts" else text
        matches = [term for term in priority if keyword_match(priority_text, (term,))]
        if matches and not any(keyword_match(text, (term,)) for term in negative):
            return {
                "topic": topic,
                "score": 99,
                "reason": f"{topic}: priority match {', '.join(matches[:4])}",
                "risk": config["risk"],
            }

    scores: dict[str, int] = {topic: 0 for topic in TOPIC_RULES}
    reasons: dict[str, list[str]] = {topic: [] for topic in TOPIC_RULES}
    for topic, config in TOPIC_RULES.items():
        for needle, weight in config["weighted"]:
            if keyword_match(text, (needle,)):
                scores[topic] += int(weight)
                reasons[topic].append(needle)
        for needle in config["negative"]:
            if keyword_match(text, (needle,)):
                scores[topic] -= 4
                reasons[topic].append(f"-{needle}")
    if default_topic in scores:
        scores[default_topic] += 2
        reasons[default_topic].append("source default")
    best_topic, best_score = max(scores.items(), key=lambda item: item[1])
    if best_score >= 4:
        return {
            "topic": best_topic,
            "score": best_score,
            "reason": f"{best_topic}: matched {', '.join(reasons[best_topic][:5])}",
            "risk": TOPIC_RULES[best_topic]["risk"],
        }
    return {
        "topic": default_topic,
        "score": scores.get(default_topic, 0),
        "reason": f"{default_topic}: source default, no strong classifier match",
        "risk": TOPIC_RULES.get(default_topic, {"risk": "Low"})["risk"],
    }


def guess_topic(title: str, summary: str, default_topic: str = "General") -> str:
    return str(classify_story(title, summary, default_topic)["topic"])


def guess_risk(topic: str, title: str, summary: str) -> str:
    text = f"{title} {summary}".lower()
    high_terms = ("communal", "election", "minor", "suicide", "sexual assault", "terror", "riot")
    if topic == "Alerts" or any(term in text for term in high_terms):
        return "High"
    if topic in {"Policy", "World", "Technology", "Science"}:
        return "Medium"
    return "Low"


def publisher_from_url(url: str) -> str:
    host = urlparse(url).netloc.replace("www.", "")
    parts = host.split(".")
    return parts[0].title() if parts else "Source"


def fetch_feed(url: str) -> list[dict[str, str]]:
    req = urllib.request.Request(url, headers=HTTP_HEADERS)
    with urllib.request.urlopen(req, timeout=20) as response:
        xml = response.read()
    root = ET.fromstring(xml)
    channel_items = root.findall(".//item")
    entries: list[dict[str, str]] = []
    for item in channel_items[:25]:
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        description = re.sub(r"<[^>]+>", "", item.findtext("description") or "").strip()
        published = (item.findtext("pubDate") or item.findtext("published") or "").strip()
        if title and link:
            entries.append(
                {
                    "title": title,
                    "url": link,
                    "summary": description[:260],
                    "published_at": published,
                    "publisher": publisher_from_url(link),
                }
            )
    return entries


def find_cluster(conn: sqlite3.Connection, title: str, topic: str = "", summary: str = "") -> str | None:
    """Return an existing story id whose headline is similar AND whose topic matches.

    The topic guard prevents a Business headline with shared keywords (e.g. 'oil',
    'price') from being merged into a Policy or Alerts cluster just because the
    Jaccard score crosses the threshold.
    """
    rows = conn.execute(
        "select id, headline, summary, topic from stories order by created_at desc limit 650"
    ).fetchall()
    for row in rows:
        if should_cluster(title, row["headline"], topic, row["topic"], summary, row["summary"]):
            return row["id"]
    return None


def calculate_story_quality(conn: sqlite3.Connection, story_id: str) -> tuple[int, str]:
    story = conn.execute("select * from stories where id = ?", (story_id,)).fetchone()
    if not story:
        return 0, "Story not found"
    source_rows = conn.execute(
        """
        select
          si.publisher,
          coalesce(
            (
              select max(sr.reliability_score)
              from source_registry sr
              where sr.publisher = si.publisher
            ),
            70
          ) as reliability_score,
          si.published_at
        from source_items si
        where si.story_id = ?
        """,
        (story_id,),
    ).fetchall()
    distinct_publishers = {row["publisher"] for row in source_rows}
    source_count = len(source_rows)
    publisher_count = len(distinct_publishers)
    avg_reliability = (
        sum(int(row["reliability_score"] or 70) for row in source_rows) / source_count
        if source_count
        else 60
    )
    score = 35
    reasons: list[str] = []

    source_points = min(25, max(0, source_count - 1) * 7 + (5 if source_count else 0))
    score += source_points
    reasons.append(f"{source_count} source item{'s' if source_count != 1 else ''}")

    diversity_points = min(20, max(0, publisher_count - 1) * 8)
    score += diversity_points
    reasons.append(f"{publisher_count} publisher{'s' if publisher_count != 1 else ''}")

    reliability_points = round((avg_reliability - 60) / 2)
    score += reliability_points
    reasons.append(f"{round(avg_reliability)} avg source reliability")

    confidence = story["cluster_confidence"] if "cluster_confidence" in story.keys() else "single"
    if confidence == "high":
        score += 10
        reasons.append("high cluster confidence")
    elif confidence == "medium":
        score += 4
        reasons.append("medium cluster confidence")
    elif confidence == "single":
        score -= 4
        reasons.append("single-source cluster")

    status = story["status"]
    if status == "Verified":
        score += 8
        reasons.append("editor verified")
    elif status == "Review":
        score -= 8
        reasons.append("human review required")

    risk = story["risk"]
    if risk == "High":
        score -= 8
        reasons.append("high-risk topic")
    elif risk == "Medium":
        score -= 3
        reasons.append("medium-risk topic")

    summary = (story["summary"] or "").strip()
    if not summary:
        score -= 20
        reasons.append("missing summary")
    elif summary == story["headline"]:
        score -= 15
        reasons.append("headline-only summary")

    published_dt = parse_datetime(story["created_at"])
    if published_dt:
        age_hours = (datetime.now(timezone.utc) - published_dt).total_seconds() / 3600
        if age_hours <= 3:
            score += 8
            reasons.append("very fresh")
        elif age_hours <= 12:
            score += 4
            reasons.append("fresh")
        elif age_hours > MAX_STORY_AGE_HOURS:
            score -= 30
            reasons.append("expired")

    if int(story["low_value"] or 0):
        score = 0
        reasons.append("marked low-value")

    score = max(0, min(100, int(round(score))))
    return score, "; ".join(reasons[:8])


def update_story_quality(conn: sqlite3.Connection, story_id: str) -> tuple[int, str]:
    score, reason = calculate_story_quality(conn, story_id)
    conn.execute(
        "update stories set story_quality_score = ?, story_quality_reason = ? where id = ?",
        (score, reason, story_id),
    )
    return score, reason


def upsert_feed_item(conn: sqlite3.Connection, item: dict[str, str]) -> bool:
    if is_spam(item["title"], item["url"]):
        return False
    if is_low_value_item(item["title"], item.get("summary", "")):
        return False
    published_dt = parse_datetime(item.get("published_at"))
    if not published_dt or not is_fresh_published_at(item.get("published_at")):
        return False
    published_iso = published_dt.isoformat(timespec="seconds")
    existing = conn.execute("select 1 from source_items where url = ?", (item["url"],)).fetchone()
    if existing:
        return False

    now = utc_now()
    classification = classify_story(item["title"], item["summary"], item.get("default_topic", "General"))
    topic = str(classification["topic"])
    story_id = find_cluster(conn, item["title"], topic, item["summary"])
    risk = guess_risk(topic, item["title"], item["summary"])
    classification_reason = str(classification["reason"])
    region = item.get("region") or ("Global" if topic == "World" else "India")

    if not story_id:
        story_id = slugify(item["title"])
        suffix = 1
        base = story_id
        while conn.execute("select 1 from stories where id = ?", (story_id,)).fetchone():
            suffix += 1
            story_id = f"{base}-{suffix}"
        conn.execute(
            """
            insert into stories
            (id, status, topic, region, risk, headline, summary, sources, updated, credibility, queue, brief, why, created_at, classification_reason, cluster_confidence)
            values (?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                story_id,
                "Review" if risk == "High" else "Developing",
                topic,
                region,
                risk,
                item["title"],
                item["summary"],
                age_label(published_dt),
                "Single source",
                "Human review required" if risk == "High" else "Needs editor review",
                item["summary"] or "Summary draft pending editor review.",
                "Impact note pending editor review.",
                published_iso,
                classification_reason,
                "single",
            ),
        )
    else:
        cluster_row = conn.execute("select headline, summary, topic, cluster_confidence from stories where id = ?", (story_id,)).fetchone()
        confidence = cluster_confidence(item["title"], cluster_row["headline"], topic, cluster_row["topic"], item["summary"], cluster_row["summary"]) if cluster_row else "medium"
        conn.execute(
            """
            update stories
            set sources = sources + 1,
                updated = ?,
                created_at = case when created_at < ? then ? else created_at end,
                credibility = case when sources + 1 >= 3 then 'Multiple credible sources' else credibility end,
                cluster_confidence = case
                  when cluster_confidence = 'high' or ? = 'high' then 'high'
                  when cluster_confidence = 'medium' or ? = 'medium' then 'medium'
                  else cluster_confidence
                end
            where id = ?
            """,
            (age_label(published_dt), published_iso, published_iso, confidence, confidence, story_id),
        )

    cursor = conn.execute(
        """
        insert into source_items
        (story_id, publisher, url, headline, snippet, published_at, angle_label, created_at)
        values (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            story_id,
            item["publisher"],
            item["url"],
            item["title"],
            item["summary"],
            published_iso,
            "Publisher report",
            now,
        ),
    )
    conn.execute(
        "insert into timeline_events (story_id, occurred_at, event_summary, source_item_id) values (?, ?, ?, ?)",
        (story_id, published_iso[11:16], f"{item['publisher']} published coverage.", cursor.lastrowid),
    )
    update_story_quality(conn, story_id)
    return True


def ingest(feeds: list[str]) -> dict[str, Any]:
    init_db()
    added = 0
    errors: list[str] = []
    with connect() as conn:
        for feed in feeds:
            started = datetime.now(timezone.utc)
            try:
                profile = FEED_PROFILES.get(feed, {})
                feed_items = fetch_feed(feed)
                latency = int((datetime.now(timezone.utc) - started).total_seconds() * 1000)
                conn.execute(
                    """
                    insert into source_health (url, status, http_status, latency_ms, error, checked_at)
                    values (?, 'OK', 200, ?, '', ?)
                    """,
                    (feed, latency, utc_now()),
                )
                update_source_registry_health(conn, feed, "OK")
                for item in feed_items:
                    if profile.get("publisher"):
                        item["publisher"] = str(profile["publisher"])
                    item["region"] = str(profile.get("region", "India"))
                    item["default_topic"] = str(profile.get("default_topic", "General"))
                    if upsert_feed_item(conn, item):
                        added += 1
            except (urllib.error.URLError, ET.ParseError, TimeoutError) as exc:
                errors.append(f"{feed}: {exc}")
                latency = int((datetime.now(timezone.utc) - started).total_seconds() * 1000)
                conn.execute(
                    """
                    insert into source_health (url, status, http_status, latency_ms, error, checked_at)
                    values (?, 'Down', null, ?, ?, ?)
                    """,
                    (feed, latency, str(exc)[:300], utc_now()),
                )
                update_source_registry_health(conn, feed, "Down", str(exc))
    return {"added": added, "errors": errors}


def check_source_health(urls: list[str]) -> dict[str, Any]:
    init_db()
    results: list[dict[str, Any]] = []
    with connect() as conn:
        for url in urls:
            started = datetime.now(timezone.utc)
            status = "Down"
            http_status: int | None = None
            error = ""
            try:
                req = urllib.request.Request(url, method="GET", headers=HTTP_HEADERS)
                with urllib.request.urlopen(req, timeout=12) as response:
                    http_status = response.status
                    status = "Healthy" if 200 <= response.status < 400 else "Warning"
            except Exception as exc:  # noqa: BLE001 - command records external source failure text.
                error = str(exc)
            latency = int((datetime.now(timezone.utc) - started).total_seconds() * 1000)
            conn.execute(
                """
                insert into source_health (url, status, http_status, latency_ms, error, checked_at)
                values (?, ?, ?, ?, ?, ?)
                """,
                (url, status, http_status, latency, error[:300], utc_now()),
            )
            update_source_registry_health(conn, url, status, error)
            results.append(
                {
                    "url": url,
                    "status": status,
                    "http_status": http_status,
                    "latency_ms": latency,
                    "error": error[:300],
                }
            )
    return {"checked": len(results), "results": results}


def story_to_dict(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    coverage_rows = conn.execute(
        "select id, publisher, angle_label, url, headline, snippet from source_items where story_id = ? order by created_at desc limit 10",
        (row["id"],),
    ).fetchall()
    timeline_rows = conn.execute(
        "select occurred_at, event_summary from timeline_events where story_id = ? order by id desc limit 8",
        (row["id"],),
    ).fetchall()
    summary = (row["summary"] or "").strip() or summary_fallback(row["headline"])
    brief = (row["brief"] or "").strip()
    if not brief or brief == "Summary draft pending editor review.":
        brief = summary
    return {
        "id": row["id"],
        "status": row["status"],
        "topic": row["topic"],
        "region": row["region"],
        "location": (row["location_override"] if "location_override" in row.keys() else "").strip()
        or infer_location(row["headline"], row["summary"], row["region"]),
        "risk": row["risk"],
        "headline": row["headline"],
        "summary": summary,
        "sources": row["sources"],
        "updated": age_label(parse_datetime(row["created_at"])) if row["created_at"] else row["updated"],
        "published_at": row["created_at"],
        "credibility": row["credibility"],
        "queue": row["queue"],
        "brief": brief,
        "why": row["why"],
        "classification_reason": row["classification_reason"] if "classification_reason" in row.keys() else "",
        "cluster_confidence": row["cluster_confidence"] if "cluster_confidence" in row.keys() else "single",
        "story_quality_score": row["story_quality_score"] if "story_quality_score" in row.keys() else 50,
        "story_quality_reason": row["story_quality_reason"] if "story_quality_reason" in row.keys() else "",
        "editor_note": row["editor_note"] if "editor_note" in row.keys() else "",
        "correction_note": row["correction_note"] if "correction_note" in row.keys() else "",
        "coverage": [
            [item["publisher"], item["angle_label"], item["url"], item["id"], item["headline"], item["snippet"]]
            for item in coverage_rows
        ],
        "timeline": [[item["occurred_at"], item["event_summary"]] for item in timeline_rows],
    }


PUBLIC_TOPIC_ORDER = [
    "Policy",
    "Business",
    "World",
    "Technology",
    "Science",
    "Sports",
    "Alerts",
    "India",
    "General",
]


def stories_to_dicts(conn, rows):
    if not rows:
        return []
    story_ids = [r["id"] for r in rows]
    placeholders = ",".join(["?"] * len(story_ids))
    coverage_rows = conn.execute(f"select story_id, id, publisher, angle_label, url, headline, snippet from source_items where story_id in ({placeholders}) order by story_id, created_at desc", story_ids).fetchall()
    timeline_rows = conn.execute(f"select story_id, occurred_at, event_summary from timeline_events where story_id in ({placeholders}) order by story_id, id desc", story_ids).fetchall()
    
    from collections import defaultdict
    c_map = defaultdict(list)
    for cr in coverage_rows:
        if len(c_map[cr["story_id"]]) < 10:
            c_map[cr["story_id"]].append(cr)
    t_map = defaultdict(list)
    for tr in timeline_rows:
        if len(t_map[tr["story_id"]]) < 8:
            t_map[tr["story_id"]].append(tr)
            
    results = []
    for row in rows:
        sid = row["id"]
        c_rows = c_map.get(sid, [])
        t_rows = t_map.get(sid, [])
        summary = (row["summary"] or "").strip() or summary_fallback(row["headline"])
        brief = (row["brief"] or "").strip()
        if not brief or brief == "Summary draft pending editor review.":
            brief = summary
        
        # Check keys just in case sqlite3.Row doesn't have them
        keys = row.keys()
        results.append({
            "id": row["id"],
            "status": row["status"],
            "topic": row["topic"],
            "region": row["region"],
            "location": (row["location_override"] if "location_override" in keys else "").strip() or infer_location(row["headline"], row["summary"], row["region"]),
            "risk": row["risk"],
            "headline": row["headline"],
            "summary": summary,
            "sources": row["sources"],
            "updated": age_label(parse_datetime(row["created_at"])) if row["created_at"] else row["updated"],
            "published_at": row["created_at"],
            "credibility": row["credibility"],
            "queue": row["queue"],
            "brief": brief,
            "why": row["why"],
            "classification_reason": row["classification_reason"] if "classification_reason" in keys else "",
            "cluster_confidence": row["cluster_confidence"] if "cluster_confidence" in keys else "single",
            "story_quality_score": row["story_quality_score"] if "story_quality_score" in keys else 50,
            "story_quality_reason": row["story_quality_reason"] if "story_quality_reason" in keys else "",
            "editor_note": row["editor_note"] if "editor_note" in keys else "",
            "correction_note": row["correction_note"] if "correction_note" in keys else "",
            "coverage": [[item["publisher"], item["angle_label"], item["url"], item["id"], item["headline"], item["snippet"]] for item in c_rows],
            "timeline": [[item["occurred_at"], item["event_summary"]] for item in t_rows],
        })
    return results

def balanced_story_rows(rows: list[sqlite3.Row]) -> list[sqlite3.Row]:
    buckets: dict[str, list[sqlite3.Row]] = {}
    for row in rows:
        topic = row["topic"] or "General"
        buckets.setdefault(topic, []).append(row)

    ordered: list[sqlite3.Row] = []
    preferred_index = {topic: index for index, topic in enumerate(PUBLIC_TOPIC_ORDER)}
    run_size = 2
    while buckets:
        topics = sorted(
            buckets,
            key=lambda topic: (
                preferred_index.get(topic, len(PUBLIC_TOPIC_ORDER)),
                -int(buckets[topic][0]["story_quality_score"] or 0),
                topic,
            ),
        )
        for topic in topics:
            chunk = buckets[topic][:run_size]
            ordered.extend(chunk)
            del buckets[topic][:run_size]
            if not buckets[topic]:
                del buckets[topic]
    return ordered


def search_stories(query: str, limit: int = 50, offset: int = 0) -> tuple[list[dict[str, Any]], int]:
    """Full-text search across headline + summary using the FTS5 index."""
    init_db()
    with connect() as conn:
        where_sql, cutoff_iso = fresh_story_where_clause()
        rows = conn.execute(
            f"""
            SELECT s.* FROM stories s
            JOIN stories_fts fts ON s.id = fts.id
            WHERE stories_fts MATCH ?
              AND {where_sql}
              AND coalesce(s.low_value, 0) = 0
            ORDER BY rank
            LIMIT ? OFFSET ?
            """,
            (query, cutoff_iso, limit, offset),
        ).fetchall()
        total = conn.execute(
            f"""
            SELECT COUNT(*) FROM stories s
            JOIN stories_fts fts ON s.id = fts.id
            WHERE stories_fts MATCH ?
              AND {where_sql}
              AND coalesce(s.low_value, 0) = 0
            """,
            (query, cutoff_iso),
        ).fetchone()[0]
        return stories_to_dicts(conn, rows), total


def list_stories(limit: int = 650, offset: int = 0, ranking: str = "balanced") -> list[dict[str, Any]]:
    init_db()
    with connect() as conn:
        where_sql, cutoff_iso = fresh_story_where_clause()
        if ranking == "quality":
            rows = conn.execute(
                f"""
                select * from stories
                where {where_sql} and coalesce(low_value, 0) = 0
                order by story_quality_score desc, created_at desc
                limit ? offset ?
                """,
                (cutoff_iso, limit, offset),
            ).fetchall()
            return stories_to_dicts(conn, rows)

        rows = conn.execute(
            f"""
            select * from stories
            where {where_sql} and coalesce(low_value, 0) = 0
            order by story_quality_score desc, created_at desc
            limit 650
            """,
            (cutoff_iso,),
        ).fetchall()
        balanced_rows = balanced_story_rows(rows)
        page_rows = balanced_rows[offset:offset + limit]
        return stories_to_dicts(conn, page_rows)


def count_stories() -> int:
    init_db()
    with connect() as conn:
        where_sql, cutoff_iso = fresh_story_where_clause()
        return conn.execute(
            f"select count(*) from stories where {where_sql} and coalesce(low_value, 0) = 0",
            (cutoff_iso,),
        ).fetchone()[0]


def count_all_stories() -> int:
    init_db()
    with connect() as conn:
        return conn.execute("select count(*) from stories").fetchone()[0]


def purge_stale_stories() -> dict[str, int]:
    init_db()
    where_sql, cutoff_iso = fresh_story_where_clause()
    with connect() as conn:
        stale_rows = conn.execute(f"select id from stories where not ({where_sql})", (cutoff_iso,)).fetchall()
        stale_ids = [row["id"] for row in stale_rows]
        if not stale_ids:
            return {"purged": 0, "remaining": count_stories()}
        placeholders = ",".join("?" for _ in stale_ids)
        for table in ("timeline_events", "source_items", "editorial_reviews"):
            conn.execute(f"delete from {table} where story_id in ({placeholders})", stale_ids)
        conn.execute(f"delete from stories where id in ({placeholders})", stale_ids)
        remaining = conn.execute("select count(*) from stories").fetchone()[0]
    return {"purged": len(stale_ids), "remaining": remaining}


def purge_low_value_stories() -> dict[str, int]:
    init_db()
    with connect() as conn:
        rows = conn.execute("select id, headline, summary from stories").fetchall()
        purge_ids = [
            row["id"]
            for row in rows
            if is_low_value_item(row["headline"], row["summary"])
        ]
        if not purge_ids:
            return {"purged": 0, "remaining": count_all_stories()}
        placeholders = ",".join("?" for _ in purge_ids)
        for table in ("timeline_events", "source_items", "editorial_reviews"):
            conn.execute(f"delete from {table} where story_id in ({placeholders})", purge_ids)
        conn.execute(f"delete from stories where id in ({placeholders})", purge_ids)
        remaining = conn.execute("select count(*) from stories").fetchone()[0]
    return {"purged": len(purge_ids), "remaining": remaining}


def refresh_story_quality_scores() -> dict[str, int]:
    init_db()
    updated = 0
    with connect() as conn:
        rows = conn.execute("select id, story_quality_score, story_quality_reason from stories").fetchall()
        for row in rows:
            score, reason = update_story_quality(conn, row["id"])
            if score != row["story_quality_score"] or reason != row["story_quality_reason"]:
                updated += 1
    return {"updated": updated, "remaining": count_all_stories()}


def refresh_classification() -> dict[str, int]:
    init_db()
    updated = 0
    with connect() as conn:
        rows = conn.execute("select id, headline, summary, topic, risk, classification_reason from stories").fetchall()
        for row in rows:
            publisher_row = conn.execute(
                "select publisher from source_items where story_id = ? order by id desc limit 1",
                (row["id"],),
            ).fetchone()
            default_topic = PUBLISHER_DEFAULT_TOPICS.get(publisher_row["publisher"], "General") if publisher_row else "General"
            classification = classify_story(row["headline"], row["summary"], default_topic)
            topic = str(classification["topic"])
            risk = guess_risk(topic, row["headline"], row["summary"])
            reason = str(classification["reason"])
            if topic != row["topic"] or risk != row["risk"] or reason != row["classification_reason"]:
                conn.execute(
                    "update stories set topic = ?, risk = ?, classification_reason = ?, status = case when ? = 'High' then 'Review' else status end where id = ?",
                    (topic, risk, reason, risk, row["id"]),
                )
                updated += 1
            update_story_quality(conn, row["id"])
    return {"updated": updated, "remaining": count_all_stories()}


def repair_story_text() -> dict[str, int]:
    init_db()
    repaired = 0
    with connect() as conn:
        rows = conn.execute("select id, headline, summary, brief from stories").fetchall()
        for row in rows:
            summary = (row["summary"] or "").strip()
            brief = (row["brief"] or "").strip()
            new_summary = summary or summary_fallback(row["headline"])
            new_brief = brief if brief and brief != "Summary draft pending editor review." else new_summary
            if new_summary != row["summary"] or new_brief != row["brief"]:
                conn.execute(
                    "update stories set summary = ?, brief = ? where id = ?",
                    (new_summary, new_brief, row["id"]),
                )
                repaired += 1
            update_story_quality(conn, row["id"])
    return {"repaired": repaired, "remaining": count_all_stories()}


def update_story_rollup(conn: sqlite3.Connection, story_id: str) -> None:
    row = conn.execute(
        """
        select
          count(*) as item_count,
          count(distinct publisher) as publisher_count,
          max(published_at) as latest_published
        from source_items
        where story_id = ?
        """,
        (story_id,),
    ).fetchone()
    source_count = int(row["item_count"] or 1)
    latest = row["latest_published"] or utc_now()
    latest_dt = parse_datetime(latest)
    conn.execute(
        """
        update stories
        set sources = ?,
            credibility = case when ? >= 3 then 'Multiple credible sources'
                               when ? = 2 then 'Two-source cluster'
                               else 'Single source' end,
            cluster_confidence = case when ? <= 1 then 'single' else cluster_confidence end,
            created_at = ?,
            updated = ?
        where id = ?
        """,
        (source_count, source_count, source_count, source_count, latest, age_label(latest_dt), story_id),
    )
    update_story_quality(conn, story_id)


def merge_story(conn: sqlite3.Connection, primary_id: str, duplicate_id: str) -> None:
    duplicate = conn.execute("select * from stories where id = ?", (duplicate_id,)).fetchone()
    primary = conn.execute("select * from stories where id = ?", (primary_id,)).fetchone()
    if not duplicate or not primary:
        return
    conn.execute("update source_items set story_id = ? where story_id = ?", (primary_id, duplicate_id))
    conn.execute("update timeline_events set story_id = ? where story_id = ?", (primary_id, duplicate_id))
    conn.execute("update editorial_reviews set story_id = ? where story_id = ?", (primary_id, duplicate_id))
    conn.execute("delete from stories where id = ?", (duplicate_id,))
    update_story_rollup(conn, primary_id)

    summary = primary["summary"] or duplicate["summary"]
    brief = primary["brief"]
    if not brief or brief == "Summary draft pending editor review.":
        brief = duplicate["brief"] or summary_fallback(primary["headline"])
    why = primary["why"] or duplicate["why"]
    risk = "High" if "High" in {primary["risk"], duplicate["risk"]} else (
        "Medium" if "Medium" in {primary["risk"], duplicate["risk"]} else "Low"
    )
    status = "Review" if risk == "High" else primary["status"]
    queue = "Human review required" if risk == "High" else primary["queue"]
    confidence = cluster_confidence(
        primary["headline"],
        duplicate["headline"],
        primary["topic"],
        duplicate["topic"],
        primary["summary"],
        duplicate["summary"],
    )
    conn.execute(
        """
        update stories
        set summary = ?, brief = ?, why = ?, risk = ?, status = ?, queue = ?,
            cluster_confidence = case
              when cluster_confidence = 'high' or ? = 'high' then 'high'
              when cluster_confidence = 'medium' or ? = 'medium' then 'medium'
              else cluster_confidence
            end
        where id = ?
        """,
        (summary, brief, why, risk, status, queue, confidence, confidence, primary_id),
    )
    conn.execute("delete from stories where id = ?", (duplicate_id,))
    update_story_rollup(conn, primary_id)


def recluster_stories() -> dict[str, int]:
    init_db()
    merged = 0
    scan_limit = int(os.environ.get("SIGNAL360_RECLUSTER_LIMIT", "500"))
    where_sql, cutoff_iso = fresh_story_where_clause()
    with connect() as conn:
        rows = conn.execute(
            f"""
            select id, headline, summary, topic, region, created_at
            from stories
            where {where_sql} and coalesce(low_value, 0) = 0
            order by created_at desc
            limit ?
            """,
            (cutoff_iso, scan_limit),
        ).fetchall()
        primaries: list[sqlite3.Row] = []
        for row in rows:
            if not conn.execute("select 1 from stories where id = ?", (row["id"],)).fetchone():
                continue
            match = None
            for primary in primaries:
                if not conn.execute("select 1 from stories where id = ?", (primary["id"],)).fetchone():
                    continue
                if should_cluster(
                    row["headline"],
                    primary["headline"],
                    row["topic"],
                    primary["topic"],
                    row["summary"],
                    primary["summary"],
                ):
                    match = primary["id"]
                    break
            if match:
                merge_story(conn, match, row["id"])
                merged += 1
            else:
                primaries.append(row)
        for row in conn.execute("select id from stories").fetchall():
            update_story_rollup(conn, row["id"])
        remaining = conn.execute("select count(*) from stories").fetchone()[0]
        multi_source = conn.execute("select count(*) from stories where sources > 1").fetchone()[0]
    return {"merged": merged, "remaining": remaining, "multi_source": multi_source, "scanned": len(rows)}


def latest_source_health(conn: sqlite3.Connection, limit: int = 1000, active_only: bool = True) -> list[sqlite3.Row]:
    params: list[Any] = []
    active_filter = ""
    if active_only:
        feeds = active_feed_urls()
        active_filter = f"where sh.url in ({','.join('?' for _ in feeds)})"
        params.extend(feeds)
    params.append(limit)
    return conn.execute(
        f"""
        select sh.*
        from source_health sh
        join (
          select url, max(checked_at) checked_at
          from source_health
          group by url
        ) latest on latest.url = sh.url and latest.checked_at = sh.checked_at
        {active_filter}
        order by sh.checked_at desc
        limit ?
        """,
        params,
    ).fetchall()


def suspicious_topic_reason(topic: str, headline: str, summary: str) -> str:
    text = f"{headline} {summary}".lower()
    business_context = re.search(
        r"\b(profit|revenue|earnings|q[1-4]|quarter|margin|shares|stock|company|plant|factory|novelis|hindalco)\b",
        text,
    )
    checks = [
        ("Technology", r"\b(police|court|cbi|death|election|minister|cabinet|quran|slaughter)\b"),
        ("Business", r"\b(fire|arrest|court|bcci|rti|police|death)\b"),
        ("World", r"\b(oppo|xiaomi|handset|smartphone|phone launch|product launch)\b"),
    ]
    for check_topic, pattern in checks:
        if topic == check_topic and re.search(pattern, text):
            if topic == "Business" and business_context and not re.search(r"\b(arrest|court|bcci|rti|police|death)\b", text):
                continue
            return f"{topic} contains sensitive/non-topic terms"
    if topic == "Alerts" and not re.search(r"\b(imd|weather|rain|monsoon|heatwave|flood|cyclone|storm|earthquake|disaster|landslide)\b", text):
        return "Alerts lacks weather/disaster terms"
    if topic == "General" and re.search(
        r"\b(cbi|court|minister|election|rbi|sensex|nifty|bcci|ai|cyber|fossil|space|imd|monsoon)\b",
        text,
    ):
        return "General contains strong topic keywords"
    return ""


def audit_quality(include_pairs: bool = True) -> dict[str, Any]:
    init_db()
    where_sql, cutoff_iso = fresh_story_where_clause()
    with connect() as conn:
        fresh_rows = conn.execute(
            f"select * from stories where {where_sql} order by created_at desc",
            (cutoff_iso,),
        ).fetchall()
        expired_count = conn.execute(f"select count(*) from stories where not ({where_sql})", (cutoff_iso,)).fetchone()[0]
        blank_summaries = conn.execute(
            f"select count(*) from stories where {where_sql} and trim(coalesce(summary, '')) = ''",
            (cutoff_iso,),
        ).fetchone()[0]
        topic_rows = conn.execute(
            f"select topic, count(*) as count from stories where {where_sql} and coalesce(low_value, 0) = 0 group by topic order by count desc",
            (cutoff_iso,),
        ).fetchall()
        source_rows = conn.execute(
            """
            select publisher, count(*) as count
            from source_items
            group by publisher
            order by count desc
            limit 15
            """
        ).fetchall()
        health_rows = latest_source_health(conn)

    public_rows = [row for row in fresh_rows if int(row["low_value"] or 0) == 0]
    single_source = sum(1 for row in public_rows if int(row["sources"] or 0) <= 1)
    multi_source = sum(1 for row in public_rows if int(row["sources"] or 0) > 1)
    suspicious: list[dict[str, Any]] = []
    low_value_examples: list[dict[str, str]] = []
    for row in fresh_rows:
        reason = suspicious_topic_reason(row["topic"], row["headline"], row["summary"])
        if reason:
            suspicious.append(
                {
                    "id": row["id"],
                    "topic": row["topic"],
                    "headline": row["headline"],
                    "reason": reason,
                    "classification_reason": row["classification_reason"] if "classification_reason" in row.keys() else "",
                }
            )
        if is_low_value_item(row["headline"], row["summary"]):
            low_value_examples.append({"id": row["id"], "headline": row["headline"]})

    possible_pairs: list[dict[str, Any]] = []
    if include_pairs:
        for i, left in enumerate(public_rows[:300]):
            for right in public_rows[i + 1 : min(len(public_rows), i + 80)]:
                confidence = cluster_confidence(
                    left["headline"],
                    right["headline"],
                    left["topic"],
                    right["topic"],
                    left["summary"],
                    right["summary"],
                )
                if confidence in {"high", "medium"}:
                    possible_pairs.append(
                        {
                            "left_id": left["id"],
                            "right_id": right["id"],
                            "confidence": confidence,
                            "left": left["headline"],
                            "right": right["headline"],
                        }
                    )
                if len(possible_pairs) >= 20:
                    break
            if len(possible_pairs) >= 20:
                break

    healthy_statuses = {"OK", "Healthy"}
    source_errors = [row for row in health_rows if row["status"] not in healthy_statuses]
    source_error_rate = (len(source_errors) / len(health_rows)) if health_rows else 0
    gates = {
        "expired_stories_zero": expired_count == 0,
        "blank_summaries_zero": blank_summaries == 0,
        "source_errors_below_25pct": source_error_rate < 0.25,
        "low_value_zero": len(low_value_examples) == 0,
    }
    score = 100
    score -= min(40, expired_count * 4)
    score -= min(25, blank_summaries * 5)
    score -= min(20, len(suspicious) * 2)
    score -= min(15, int(source_error_rate * 100))
    score = max(0, score)
    summary = {
        "generated_at": utc_now(),
        "quality_score": score,
        "gates": gates,
        "total_fresh_stories": len(public_rows),
        "stored_fresh_stories": len(fresh_rows),
        "expired_story_count": expired_count,
        "blank_summaries": blank_summaries,
        "single_source_clusters": single_source,
        "multi_source_clusters": multi_source,
        "topic_distribution": {row["topic"]: row["count"] for row in topic_rows},
        "top_sources": {row["publisher"]: row["count"] for row in source_rows},
        "suspicious_topic_matches": suspicious[:25],
        "possible_duplicate_pairs": possible_pairs,
        "low_value_content_count": len(low_value_examples),
        "low_value_examples": low_value_examples[:20],
        "source_health_summary": {
            "checked_sources": len(health_rows),
            "ok": len(health_rows) - len(source_errors),
            "errors": len(source_errors),
            "error_rate": round(source_error_rate, 3),
        },
    }
    return summary


def print_quality_audit(summary: dict[str, Any]) -> None:
    print("Signal360 quality audit")
    print(f"Generated: {summary['generated_at']}")
    print(f"Quality score: {summary['quality_score']}/100")
    print(
        "Stories: "
        f"{summary['total_fresh_stories']} fresh public, "
        f"{summary['expired_story_count']} expired, "
        f"{summary['blank_summaries']} blank summaries"
    )
    print(
        "Clusters: "
        f"{summary['multi_source_clusters']} multi-source, "
        f"{summary['single_source_clusters']} single-source"
    )
    print("Topics:", ", ".join(f"{k}={v}" for k, v in summary["topic_distribution"].items()) or "none")
    print("Source health:", json.dumps(summary["source_health_summary"], ensure_ascii=False))
    if summary["suspicious_topic_matches"]:
        print("Suspicious classifications:")
        for item in summary["suspicious_topic_matches"][:8]:
            print(f"  - {item['topic']}: {item['headline']} ({item['reason']})")
    if summary["possible_duplicate_pairs"]:
        print("Possible duplicate pairs:")
        for item in summary["possible_duplicate_pairs"][:5]:
            print(f"  - {item['confidence']}: {item['left']} <> {item['right']}")
    print("\nJSON summary:")
    print(json.dumps(summary, indent=2, ensure_ascii=False))


CLASSIFIER_REGRESSION_CASES: tuple[dict[str, str], ...] = (
    {
        "name": "Twisha CBI judges",
        "headline": "CBI to probe Twisha Sharma death case as family demands inquiry into mother-in-law Giribala Singh's calls to judges",
        "summary": "Madhya Pradesh government proposed a CBI probe into the death case and family allegations involving judges and officials.",
        "default_topic": "General",
        "expected": "Policy",
    },
    {
        "name": "Quran qurbani cattle slaughter",
        "headline": "'Quran mandates qurbani': AJUP chief Humayun Kabir stirs row after Bengal cattle slaughter curb",
        "summary": "A political storm erupted over cow slaughter restrictions ahead of Eid.",
        "default_topic": "General",
        "expected": "Policy",
    },
    {
        "name": "Tamil Nadu cabinet ministers",
        "headline": "22 Ministers aged below 50: Cabinet signals generational shift in Tamil Nadu politics",
        "summary": "Data on TVK Ministers shows changes in the state cabinet and chief ministerial team.",
        "default_topic": "General",
        "expected": "Policy",
    },
    {
        "name": "Oppo handset launch",
        "headline": "Oppo Find X9 Ultra Review: Camera crowns the complete smartphone package",
        "summary": "The Android handset launch includes chipset, camera and battery upgrades.",
        "default_topic": "General",
        "expected": "Technology",
    },
    {
        "name": "Xiaomi launch",
        "headline": "Xiaomi 17T India launch date announced; phone to arrive after global debut",
        "summary": "The smartphone will include a new chipset and Android software features.",
        "default_topic": "General",
        "expected": "Technology",
    },
    {
        "name": "Fossils",
        "headline": "Ancient polystrate fossils found through rock layers spark debate",
        "summary": "Scientists say the fossil evidence needs careful geological research.",
        "default_topic": "General",
        "expected": "Science",
    },
    {
        "name": "BCCI RTI",
        "headline": "Bat for the better: On the BCCI and the RTI Act",
        "summary": "The piece discusses tax exemptions and right to information obligations.",
        "default_topic": "Sports",
        "expected": "Policy",
    },
    {
        "name": "H-1B layoffs",
        "headline": "H-1B visa holders hit by layoffs as technology firms cut jobs",
        "summary": "Employment uncertainty grows for workers after job losses.",
        "default_topic": "Technology",
        "expected": "Business",
    },
    {
        "name": "Heatwave alert",
        "headline": "IMD issues red alert as heatwave pushes power demand to record high",
        "summary": "Weather officials warned of extreme heat across north India.",
        "default_topic": "General",
        "expected": "Alerts",
    },
    {
        "name": "Phone word false positive",
        "headline": "Police examine phone records in minister death case",
        "summary": "Court filings mention call data and CBI inquiry requests.",
        "default_topic": "General",
        "expected": "Policy",
    },
)


def test_quality() -> dict[str, Any]:
    init_db()
    failures: list[dict[str, Any]] = []
    classifier_results: list[dict[str, str]] = []
    for case in CLASSIFIER_REGRESSION_CASES:
        result = classify_story(case["headline"], case["summary"], case["default_topic"])
        actual = str(result["topic"])
        passed = actual == case["expected"]
        classifier_results.append(
            {
                "name": case["name"],
                "expected": case["expected"],
                "actual": actual,
                "reason": str(result["reason"]),
                "status": "PASS" if passed else "FAIL",
            }
        )
        if not passed:
            failures.append({"type": "classifier", **classifier_results[-1]})

    audit = audit_quality(include_pairs=True)
    for gate, passed in audit["gates"].items():
        if not passed:
            failures.append({"type": "quality_gate", "gate": gate})
    if audit["suspicious_topic_matches"]:
        failures.append(
            {
                "type": "suspicious_classifications",
                "count": len(audit["suspicious_topic_matches"]),
                "examples": audit["suspicious_topic_matches"][:3],
            }
        )
    with connect() as conn:
        registry = {
            "known_sources": conn.execute("select count(*) from source_registry").fetchone()[0],
            "active_sources": conn.execute("select count(*) from source_registry where status = 'ACTIVE'").fetchone()[0],
            "paused_sources": conn.execute("select count(*) from source_registry where status = 'PAUSED'").fetchone()[0],
        }
    if registry["active_sources"] == 0:
        failures.append({"type": "source_registry", "message": "No active sources"})

    return {
        "ok": not failures,
        "generated_at": utc_now(),
        "classifier": classifier_results,
        "quality": {
            "score": audit["quality_score"],
            "gates": audit["gates"],
            "fresh_stories": audit["total_fresh_stories"],
            "expired": audit["expired_story_count"],
            "blank_summaries": audit["blank_summaries"],
            "suspicious": len(audit["suspicious_topic_matches"]),
            "possible_duplicates": len(audit["possible_duplicate_pairs"]),
        },
        "source_registry": registry,
        "failures": failures,
    }


def print_test_quality(result: dict[str, Any]) -> None:
    print("Signal360 quality regression tests")
    print(f"Generated: {result['generated_at']}")
    print(f"Status: {'PASS' if result['ok'] else 'FAIL'}")
    print("Classifier cases:")
    for item in result["classifier"]:
        print(f"  {item['status']} {item['name']}: expected {item['expected']}, got {item['actual']} ({item['reason']})")
    quality = result["quality"]
    print(
        "Quality gates: "
        f"score={quality['score']}, fresh={quality['fresh_stories']}, "
        f"expired={quality['expired']}, blank={quality['blank_summaries']}, suspicious={quality['suspicious']}"
    )
    print("Source registry:", json.dumps(result["source_registry"], ensure_ascii=False))
    if result["failures"]:
        print("Failures:")
        for failure in result["failures"]:
            print("  -", json.dumps(failure, ensure_ascii=False))
    print("\nJSON summary:")
    print(json.dumps(result, indent=2, ensure_ascii=False))


def list_source_registry() -> list[dict[str, Any]]:
    init_db()
    with connect() as conn:
        rows = conn.execute(
            """
            select
              sr.*,
              coalesce(items.item_count, 0) as item_count
            from source_registry sr
            left join (
              select publisher, count(*) as item_count
              from source_items
              group by publisher
            ) items on items.publisher = sr.publisher
            order by
              case sr.status when 'ACTIVE' then 0 else 1 end,
              sr.publisher,
              sr.default_topic,
              sr.url
            """
        ).fetchall()
        return [dict(row) for row in rows]


def set_source_status(payload: dict[str, Any]) -> dict[str, Any]:
    init_db()
    url = str(payload.get("url", "")).strip()
    status = str(payload.get("status", "ACTIVE")).strip().upper()
    if status not in {"ACTIVE", "PAUSED"}:
        raise ValueError("Unsupported source status")
    with connect() as conn:
        row = conn.execute("select * from source_registry where url = ?", (url,)).fetchone()
        if not row:
            raise KeyError(url)
        conn.execute(
            "update source_registry set status = ?, updated_at = ? where url = ?",
            (status, utc_now(), url),
        )
        updated = conn.execute("select * from source_registry where url = ?", (url,)).fetchone()
        return dict(updated)


def duplicate_suggestions(limit: int = 20) -> list[dict[str, Any]]:
    return audit_quality(include_pairs=True)["possible_duplicate_pairs"][:limit]


def pipeline_refresh(feeds: list[str] | None = None) -> dict[str, Any]:
    with _refresh_lock:
        started_at = utc_now()
        before_total = count_all_stories()
        before_fresh = count_stories()
        with connect() as conn:
            before_multi = conn.execute("select count(*) from stories where sources > 1").fetchone()[0]

        selected_feeds = feeds if feeds else active_feed_urls()
        ingest_result = ingest(selected_feeds)
        stale_result = purge_stale_stories()
        low_value_result = purge_low_value_stories()
        repair_result = repair_story_text()
        classification_result = refresh_classification()
        recluster_result = recluster_stories()
        quality_scores_result = refresh_story_quality_scores()

        after_total = count_all_stories()
        after_fresh = count_stories()
        with connect() as conn:
            after_multi = conn.execute("select count(*) from stories where sources > 1").fetchone()[0]
            blank_summaries = conn.execute(
                "select count(*) from stories where trim(coalesce(summary, '')) = ''"
            ).fetchone()[0]
            topic_rows = conn.execute(
                "select topic, count(*) as count from stories group by topic order by count desc"
            ).fetchall()
            source_rows = conn.execute(
                """
                select publisher, count(*) as count
                from source_items
                group by publisher
                order by count desc
                limit 15
                """
            ).fetchall()

        result = {
            "before": {
                "stored": before_total,
                "fresh": before_fresh,
                "multi_source": before_multi,
            },
            "ingest": ingest_result,
            "purge_stale": stale_result,
            "purge_low_value": low_value_result,
            "repair_text": repair_result,
            "classification": classification_result,
            "recluster": recluster_result,
            "story_quality": quality_scores_result,
            "after": {
                "stored": after_total,
                "fresh": after_fresh,
                "multi_source": after_multi,
                "single_source": max(0, after_fresh - after_multi),
                "blank_summaries": blank_summaries,
            },
            "topics": {row["topic"]: row["count"] for row in topic_rows},
            "top_sources": {row["publisher"]: row["count"] for row in source_rows},
            "errors": ingest_result.get("errors", []),
            "active_feeds": len(selected_feeds),
        }
        audit = audit_quality(include_pairs=False)
        regression = test_quality()
        status = "PASS" if all(audit["gates"].values()) else "WARN"
        if not regression["ok"]:
            status = "FAIL"
        result["quality"] = {
            "status": status,
            "score": audit["quality_score"],
            "gates": audit["gates"],
            "suspicious_classifications": len(audit["suspicious_topic_matches"]),
            "source_health": audit["source_health_summary"],
        }
        result["regression"] = {
            "ok": regression["ok"],
            "failures": regression["failures"],
            "classifier_cases": len(regression["classifier"]),
        }
        with connect() as conn:
            conn.execute(
                """
                insert into refresh_runs (started_at, finished_at, status, quality_score, summary_json)
                values (?, ?, ?, ?, ?)
                """,
                (started_at, utc_now(), status, audit["quality_score"], json.dumps(result, ensure_ascii=False)),
            )
        return result


def list_locations() -> list[dict[str, Any]]:
    init_db()
    with connect() as conn:
        where_sql, cutoff_iso = fresh_story_where_clause()
        rows = conn.execute(
            f"""
            select headline, summary, region, location_override
            from stories
            where {where_sql} and coalesce(low_value, 0) = 0
            order by created_at desc
            limit 650
            """,
            (cutoff_iso,),
        ).fetchall()
    counts: dict[str, int] = {}
    for row in rows:
        location = (row["location_override"] or "").strip() or infer_location(row["headline"], row["summary"], row["region"])
        if location in {"India", "Global"}:
            continue
        counts[location] = counts.get(location, 0) + 1
    active = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    inactive = [(location, 0) for location in ALL_INDIAN_LOCATIONS if location not in counts]
    return [{"location": location, "count": count} for location, count in active + inactive]


TREND_STOPWORDS = {
    "about",
    "after",
    "again",
    "against",
    "amid",
    "before",
    "being",
    "city",
    "could",
    "developing",
    "during",
    "friday",
    "from",
    "have",
    "indians",
    "into",
    "league",
    "latest",
    "monday",
    "match",
    "matches",
    "minister",
    "more",
    "over",
    "premier",
    "saturday",
    "says",
    "south",
    "sunday",
    "than",
    "that",
    "their",
    "this",
    "thursday",
    "today",
    "tuesday",
    "test",
    "wednesday",
    "what",
    "will",
    "with",
    "world",
    "super",
    "latest",
    "live",
    "score",
    "scores",
    "updates",
    "report",
    "reports",
    "story",
    "stories",
    "video",
    "india",
    "indian",
    "news",
    "company",
    "party",
    "court",
    "kings",
    "titans",
    "the",
    "a",
    "an",
}


def valid_trend_label(label: str) -> bool:
    words = label.split()
    if not words:
        return False
    normalized = " ".join(word.lower() for word in words)
    if normalized in {"developing story", "publisher report", "editor review", "impact note"}:
        return False
    if all(word.lower() in TREND_STOPWORDS for word in words):
        return False
    first = words[0].lower()
    if first in {"the", "a", "an"}:
        return False
    if len(words) == 1 and first in TREND_STOPWORDS:
        return False
    if len(words) == 1 and not label.isupper() and label not in {"Trump", "Modi", "Dhoni"}:
        return False
    if len(words) == 1 and len(label) < 5:
        return False
    return True


def trend_terms(text: str) -> list[str]:
    words = re.findall(r"[A-Za-z][A-Za-z0-9&.-]+", text)
    cleaned = [w for w in words if len(w) > 2 and w.lower() not in TREND_STOPWORDS]
    terms: list[str] = []
    for word in cleaned:
        if word[:1].isupper() or word.isupper():
            terms.append(word.strip(".,:;!?"))
    for size in (3, 2):
        for index in range(0, max(0, len(cleaned) - size + 1)):
            phrase_words = cleaned[index : index + size]
            if any(w[:1].isupper() or w.isupper() for w in phrase_words):
                terms.append(" ".join(w.strip(".,:;!?") for w in phrase_words))
    return terms


def list_trends(limit: int = 18) -> list[dict[str, Any]]:
    init_db()
    with connect() as conn:
        where_sql, cutoff_iso = fresh_story_where_clause()
        rows = conn.execute(
            f"""
            select id, headline, summary, topic, region, sources
            from stories
            where {where_sql} and coalesce(low_value, 0) = 0
            order by created_at desc
            limit 650
            """,
            (cutoff_iso,),
        ).fetchall()
    trend_map: dict[str, dict[str, Any]] = {}
    for row in rows:
        text = f"{row['headline']} {row['summary']}"
        for term in trend_terms(text):
            if not valid_trend_label(term):
                continue
            key = term.lower()
            if len(key) < 4:
                continue
            trend = trend_map.setdefault(
                key,
                {
                    "label": term,
                    "score": 0,
                    "stories": set(),
                    "topics": {},
                    "regions": {},
                },
            )
            trend["score"] += 1 + int(row["sources"] or 0)
            trend["stories"].add(row["id"])
            trend["topics"][row["topic"]] = trend["topics"].get(row["topic"], 0) + 1
            trend["regions"][row["region"]] = trend["regions"].get(row["region"], 0) + 1
    ranked = sorted(
        trend_map.values(),
        key=lambda item: (len(item["stories"]), item["score"]),
        reverse=True,
    )
    output = []
    for item in ranked[:limit]:
        top_topic = max(item["topics"], key=item["topics"].get)
        top_region = max(item["regions"], key=item["regions"].get)
        output.append(
            {
                "label": item["label"],
                "score": item["score"],
                "story_count": len(item["stories"]),
                "topic": top_topic,
                "region": top_region,
            }
        )
    return output


def update_review(story_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    init_db()
    decision = str(payload.get("decision", "Request edit"))
    notes = str(payload.get("notes", ""))
    reviewer = str(payload.get("reviewer", "editor"))
    status_map = {
        "Approve": ("Verified", "Ready to publish"),
        "Request edit": ("Developing", "Needs editor revision"),
        "Mark developing": ("Developing", "Developing story"),
        "Legal review": ("Review", "Legal review required"),
    }
    status, queue = status_map.get(decision, ("Review", "Needs editor review"))
    with connect() as conn:
        row = conn.execute("select * from stories where id = ?", (story_id,)).fetchone()
        if not row:
            raise KeyError(story_id)
        conn.execute(
            "update stories set status = ?, queue = ?, approved_at = case when ? = 'Approve' then ? else approved_at end where id = ?",
            (status, queue, decision, utc_now(), story_id),
        )
        conn.execute(
            "insert into editorial_reviews (story_id, decision, notes, reviewer, reviewed_at) values (?, ?, ?, ?, ?)",
            (story_id, decision, notes, reviewer, utc_now()),
        )
        updated = conn.execute("select * from stories where id = ?", (story_id,)).fetchone()
        return story_to_dict(conn, updated)


def update_story_metadata(story_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    init_db()
    allowed_topics = {"General", "India", "World", "Business", "Policy", "Technology", "Science", "Sports", "Alerts"}
    topic = str(payload.get("topic", "")).strip()
    status = str(payload.get("status", "")).strip()
    location = str(payload.get("location", "")).strip()
    editor_note = str(payload.get("editor_note", "")).strip()
    correction_note = str(payload.get("correction_note", "")).strip()
    if topic and topic not in allowed_topics:
        raise ValueError("Unsupported topic")
    if status and status not in {"Verified", "Developing", "Review"}:
        raise ValueError("Unsupported status")
    with connect() as conn:
        row = conn.execute("select * from stories where id = ?", (story_id,)).fetchone()
        if not row:
            raise KeyError(story_id)
        next_topic = topic or row["topic"]
        next_status = status or row["status"]
        next_location = location or row["location_override"]
        next_editor_note = editor_note if "editor_note" in payload else row["editor_note"]
        next_correction_note = correction_note if "correction_note" in payload else row["correction_note"]
        region = "Global" if next_topic == "World" else "India"
        queue = "Ready to publish" if next_status == "Verified" else (
            "Legal review required" if next_status == "Review" else row["queue"]
        )
        conn.execute(
            """
            update stories
            set topic = ?, status = ?, region = ?, queue = ?, location_override = ?,
                editor_note = ?, correction_note = ?,
                classification_reason = case when ? != topic then ? else classification_reason end
            where id = ?
            """,
            (
                next_topic,
                next_status,
                region,
                queue,
                next_location,
                next_editor_note,
                next_correction_note,
                topic,
                f"Editor override: {next_topic}",
                story_id,
            ),
        )
        conn.execute(
            "insert into editorial_reviews (story_id, decision, notes, reviewer, reviewed_at) values (?, ?, ?, ?, ?)",
            (
                story_id,
                "Metadata update",
                json.dumps(
                    {
                        "topic": next_topic,
                        "status": next_status,
                        "location": next_location,
                        "editor_note": next_editor_note,
                        "correction_note": next_correction_note,
                    },
                    ensure_ascii=False,
                ),
                "editor",
                utc_now(),
            ),
        )
        updated = conn.execute("select * from stories where id = ?", (story_id,)).fetchone()
        return story_to_dict(conn, updated)


def mark_story_low_value(story_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    init_db()
    notes = str(payload.get("notes", "Marked low-value by editor")).strip()
    with connect() as conn:
        row = conn.execute("select id from stories where id = ?", (story_id,)).fetchone()
        if not row:
            raise KeyError(story_id)
        conn.execute("update stories set low_value = 1, queue = 'Removed from public feed' where id = ?", (story_id,))
        conn.execute(
            "insert into editorial_reviews (story_id, decision, notes, reviewer, reviewed_at) values (?, ?, ?, ?, ?)",
            (story_id, "Mark low-value", notes, "editor", utc_now()),
        )
    return {"id": story_id, "low_value": True}


def manual_merge_story(source_story_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    init_db()
    target_story_id = str(payload.get("target_story_id", "")).strip()
    notes = str(payload.get("notes", "Manual merge")).strip()
    if not target_story_id or target_story_id == source_story_id:
        raise ValueError("Choose a different target story id")
    with connect() as conn:
        if not conn.execute("select 1 from stories where id = ?", (source_story_id,)).fetchone():
            raise KeyError(source_story_id)
        if not conn.execute("select 1 from stories where id = ?", (target_story_id,)).fetchone():
            raise KeyError(target_story_id)
        merge_story(conn, target_story_id, source_story_id)
        conn.execute(
            "insert into editorial_reviews (story_id, decision, notes, reviewer, reviewed_at) values (?, ?, ?, ?, ?)",
            (target_story_id, "Manual merge", f"{source_story_id}: {notes}", "editor", utc_now()),
        )
        updated = conn.execute("select * from stories where id = ?", (target_story_id,)).fetchone()
        return story_to_dict(conn, updated)


def split_source_from_cluster(story_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    init_db()
    source_item_id = int(payload.get("source_item_id", 0))
    notes = str(payload.get("notes", "Split source from cluster")).strip()
    with connect() as conn:
        source = conn.execute("select * from source_items where id = ? and story_id = ?", (source_item_id, story_id)).fetchone()
        old_story = conn.execute("select * from stories where id = ?", (story_id,)).fetchone()
        if not source or not old_story:
            raise KeyError(story_id)
        new_id = f"{slugify(source['headline'])}-{source_item_id}"
        classification = classify_story(source["headline"], source["snippet"], old_story["topic"])
        topic = str(classification["topic"])
        risk = guess_risk(topic, source["headline"], source["snippet"])
        region = "Global" if topic == "World" else "India"
        now = utc_now()
        conn.execute(
            """
            insert or ignore into stories
            (id, status, topic, region, risk, headline, summary, sources, updated, credibility, queue, brief, why,
             created_at, classification_reason, cluster_confidence)
            values (?, ?, ?, ?, ?, ?, ?, 1, ?, 'Single source', ?, ?, ?, ?, ?, 'single')
            """,
            (
                new_id,
                "Review" if risk == "High" else "Developing",
                topic,
                region,
                risk,
                source["headline"],
                source["snippet"] or summary_fallback(source["headline"]),
                age_label(parse_datetime(source["published_at"])),
                "Human review required" if risk == "High" else "Needs editor review",
                source["snippet"] or summary_fallback(source["headline"]),
                why_it_matters(topic),
                source["published_at"] or now,
                classification["reason"],
            ),
        )
        conn.execute("update source_items set story_id = ? where id = ?", (new_id, source_item_id))
        conn.execute("update timeline_events set story_id = ? where source_item_id = ?", (new_id, source_item_id))
        conn.execute(
            "insert into editorial_reviews (story_id, decision, notes, reviewer, reviewed_at) values (?, ?, ?, ?, ?)",
            (story_id, "Split source", f"source_item={source_item_id}; new_story={new_id}; {notes}", "editor", utc_now()),
        )
        update_story_rollup(conn, story_id)
        update_story_rollup(conn, new_id)
        updated = conn.execute("select * from stories where id = ?", (new_id,)).fetchone()
        return story_to_dict(conn, updated)


def create_correction(payload: dict[str, Any]) -> dict[str, Any]:
    init_db()
    issue = str(payload.get("issue", "")).strip()
    if len(issue) < 12:
        raise ValueError("Correction issue is too short")
    with connect() as conn:
        cursor = conn.execute(
            """
            insert into correction_requests
            (story_id, requester_email, issue, evidence_url, created_at)
            values (?, ?, ?, ?, ?)
            """,
            (
                str(payload.get("story_id", "")).strip(),
                str(payload.get("requester_email", "")).strip(),
                issue,
                str(payload.get("evidence_url", "")).strip(),
                utc_now(),
            ),
        )
        return {"id": cursor.lastrowid, "status": "Open"}


def create_grievance(payload: dict[str, Any]) -> dict[str, Any]:
    init_db()
    details = str(payload.get("details", "")).strip()
    if len(details) < 12:
        raise ValueError("Grievance details are too short")
    request_type = str(payload.get("request_type", "General complaint")).strip()
    with connect() as conn:
        cursor = conn.execute(
            """
            insert into grievance_requests
            (request_type, requester_name, requester_email, related_url, details, created_at)
            values (?, ?, ?, ?, ?, ?)
            """,
            (
                request_type,
                str(payload.get("requester_name", "")).strip(),
                str(payload.get("requester_email", "")).strip(),
                str(payload.get("related_url", "")).strip(),
                details,
                utc_now(),
            ),
        )
        return {"id": cursor.lastrowid, "status": "Open", "assigned_to": "Grievance Officer"}


def admin_audit() -> dict[str, Any]:
    init_db()
    with connect() as conn:
        corrections = conn.execute(
            "select * from correction_requests order by created_at desc limit 20"
        ).fetchall()
        grievances = conn.execute(
            "select * from grievance_requests order by created_at desc limit 20"
        ).fetchall()
        reviews = conn.execute(
            "select * from editorial_reviews order by reviewed_at desc limit 20"
        ).fetchall()
        health = latest_source_health(conn, limit=20)
        refresh_rows = conn.execute(
            "select * from refresh_runs order by id desc limit 10"
        ).fetchall()
        return {
            "corrections": [dict(row) for row in corrections],
            "grievances": [dict(row) for row in grievances],
            "reviews": [dict(row) for row in reviews],
            "source_health": [dict(row) for row in health],
            "sources": list_source_registry(),
            "duplicate_suggestions": duplicate_suggestions(limit=12),
            "refresh_runs": [dict(row) for row in refresh_rows],
            "quality": audit_quality(include_pairs=False),
        }


def last_refresh_run() -> dict[str, Any] | None:
    init_db()
    with connect() as conn:
        row = conn.execute("select * from refresh_runs order by id desc limit 1").fetchone()
        return dict(row) if row else None


def seed_from_static() -> None:
    init_db()
    seed_path = ROOT / "seed.json"
    if seed_path.exists():
        seed = json.loads(seed_path.read_text(encoding="utf-8"))
    else:
        # Legacy fallback: parse data.js with regex — fragile, prefer seed.json.
        print(
            "WARNING: seed.json not found; falling back to regex-parsing data.js. "
            "Run 'python server.py export-seed' to generate seed.json.",
            file=sys.stderr,
        )
        data_path = ROOT / "data.js"
        text = data_path.read_text(encoding="utf-8")
        match = re.search(r"const stories = (\[.*\]);\s*$", text, re.S)
        if not match:
            raise RuntimeError("Could not parse data.js — create seed.json instead")
        jsonish = re.sub(r"([{,]\s*)([A-Za-z_][A-Za-z0-9_]*)\s*:", r'\1"\2":', match.group(1))
        seed = json.loads(jsonish)
    now = utc_now()
    with connect() as conn:
        for story in seed:
            conn.execute(
                """
                insert or ignore into stories
                (id, status, topic, region, risk, headline, summary, sources, updated, credibility, queue, brief, why, created_at)
                values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    story["id"],
                    story["status"],
                    story["topic"],
                    story["region"],
                    story["risk"],
                    story["headline"],
                    story["summary"],
                    story["sources"],
                    story["updated"],
                    story["credibility"],
                    story["queue"],
                    story["brief"],
                    story["why"],
                    now,
                ),
            )
            for name, angle, url in story["coverage"]:
                url = f"{PUBLIC_BASE_URL}/demo-sources/{slugify(name)}/{story['id']}"
                conn.execute(
                    """
                    insert or ignore into source_items
                    (story_id, publisher, url, headline, snippet, angle_label, created_at)
                    values (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (story["id"], name, url, story["headline"], story["summary"], angle, now),
                )
            for event_time, event in story["timeline"]:
                conn.execute(
                    "insert into timeline_events (story_id, occurred_at, event_summary) values (?, ?, ?)",
                    (story["id"], event_time, event),
                )


class SignalHandler(SimpleHTTPRequestHandler):
    # Sensitive file extensions that must never be served directly.
    _BLOCKED_EXTENSIONS = (".sqlite3", ".sqlite", ".db", ".py", ".pyc")

    def end_headers(self) -> None:
        # Use the configured origin; fall back to the request Origin header so
        # local dev (file:// or localhost) still works without extra config.
        origin = ALLOWED_ORIGIN or self.headers.get("Origin", "*")
        self.send_header("Access-Control-Allow-Origin", origin)
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Cache-Control", "no-store, max-age=0")
        super().end_headers()

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self.end_headers()

    def do_GET(self) -> None:
        # Block direct downloads of database files, server source, and bytecode.
        clean_path = self.path.split("?")[0].lower()
        if any(clean_path.endswith(ext) for ext in self._BLOCKED_EXTENSIONS):
            self.send_json({"error": "Not found"}, status=404)
            return
        if self.path == "/api/health":
            last_refresh = last_refresh_run()
            self.send_json({
                "ok": True,
                "time": utc_now(),
                "fresh_story_count": count_stories(),
                "stored_story_count": count_all_stories(),
                "max_story_age_hours": MAX_STORY_AGE_HOURS,
                "last_refresh": last_refresh,
                "scheduler": _scheduler_state,
            })
            return
        if self.path.startswith("/api/stories"):
            from urllib.parse import parse_qs, urlparse as _urlp
            qs = parse_qs(_urlp(self.path).query)
            try:
                limit = min(max(int((qs.get("limit") or ["650"])[0]), 1), 650)
                offset = max(int((qs.get("offset") or ["0"])[0]), 0)
            except (ValueError, IndexError):
                limit, offset = 650, 0
            ranking = (qs.get("ranking") or ["balanced"])[0]
            if ranking not in {"balanced", "quality"}:
                ranking = "balanced"
            query = (qs.get("q") or [""])[0].strip()
            if query:
                try:
                    stories, total = search_stories(query, limit=limit, offset=offset)
                except Exception:
                    # Malformed FTS query (e.g. bare operators) — return empty
                    stories, total = [], 0
                self.send_json({"stories": stories, "total": total, "limit": limit,
                                "offset": offset, "ranking": ranking, "q": query})
            else:
                stories = list_stories(limit=limit, offset=offset, ranking=ranking)
                total = count_stories()
                self.send_json({"stories": stories, "total": total, "limit": limit,
                                "offset": offset, "ranking": ranking})
            return
        if self.path.startswith("/api/trends"):
            self.send_json({"trends": list_trends()})
            return
        if self.path.startswith("/api/locations"):
            self.send_json({"locations": list_locations()})
            return
        if self.path == "/api/admin/audit":
            if not self.is_authorized():
                self.send_json({"error": "Unauthorized"}, status=401)
                return
            self.send_json(admin_audit())
            return
        super().do_GET()

    def do_POST(self) -> None:
        if self.path == "/api/admin/login":
            payload = self.read_json()
            self.send_json({"ok": payload.get("token") == ADMIN_TOKEN})
            return
        if self.path in ("/api/corrections", "/api/grievances"):
            if is_rate_limited(self.client_address[0]):
                self.send_json({"error": "Too many requests — please wait before submitting again"}, status=429)
                return
        if self.path == "/api/corrections":
            try:
                self.send_json({"request": create_correction(self.read_json())}, status=201)
            except ValueError as exc:
                self.send_json({"error": str(exc)}, status=400)
            return
        if self.path == "/api/grievances":
            try:
                self.send_json({"request": create_grievance(self.read_json())}, status=201)
            except ValueError as exc:
                self.send_json({"error": str(exc)}, status=400)
            return
        if self.path.startswith("/api/admin/stories/") and self.path.endswith("/review"):
            if not self.is_authorized():
                self.send_json({"error": "Unauthorized"}, status=401)
                return
            story_id = self.path.split("/")[4]
            try:
                self.send_json({"story": update_review(story_id, self.read_json())})
            except KeyError:
                self.send_json({"error": "Story not found"}, status=404)
            return
        if self.path.startswith("/api/admin/stories/") and self.path.endswith("/metadata"):
            if not self.is_authorized():
                self.send_json({"error": "Unauthorized"}, status=401)
                return
            story_id = self.path.split("/")[4]
            try:
                self.send_json({"story": update_story_metadata(story_id, self.read_json())})
            except ValueError as exc:
                self.send_json({"error": str(exc)}, status=400)
            except KeyError:
                self.send_json({"error": "Story not found"}, status=404)
            return
        if self.path.startswith("/api/admin/stories/") and self.path.endswith("/low-value"):
            if not self.is_authorized():
                self.send_json({"error": "Unauthorized"}, status=401)
                return
            story_id = self.path.split("/")[4]
            try:
                self.send_json({"story": mark_story_low_value(story_id, self.read_json())})
            except KeyError:
                self.send_json({"error": "Story not found"}, status=404)
            return
        if self.path.startswith("/api/admin/stories/") and self.path.endswith("/merge"):
            if not self.is_authorized():
                self.send_json({"error": "Unauthorized"}, status=401)
                return
            story_id = self.path.split("/")[4]
            try:
                self.send_json({"story": manual_merge_story(story_id, self.read_json())})
            except ValueError as exc:
                self.send_json({"error": str(exc)}, status=400)
            except KeyError:
                self.send_json({"error": "Story not found"}, status=404)
            return
        if self.path.startswith("/api/admin/stories/") and self.path.endswith("/split-source"):
            if not self.is_authorized():
                self.send_json({"error": "Unauthorized"}, status=401)
                return
            story_id = self.path.split("/")[4]
            try:
                self.send_json({"story": split_source_from_cluster(story_id, self.read_json())})
            except (ValueError, TypeError) as exc:
                self.send_json({"error": str(exc)}, status=400)
            except KeyError:
                self.send_json({"error": "Story/source not found"}, status=404)
            return
        if self.path == "/api/admin/sources/status":
            if not self.is_authorized():
                self.send_json({"error": "Unauthorized"}, status=401)
                return
            try:
                self.send_json({"source": set_source_status(self.read_json())})
            except ValueError as exc:
                self.send_json({"error": str(exc)}, status=400)
            except KeyError:
                self.send_json({"error": "Source not found"}, status=404)
            return
        self.send_json({"error": "Not found"}, status=404)

    def read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if not length:
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def is_authorized(self) -> bool:
        return self.headers.get("Authorization") == f"Bearer {ADMIN_TOKEN}"

    def send_json(self, payload: dict[str, Any], status: int = 200) -> None:
        body = json.dumps(payload).encode("utf-8")
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            pass


def scheduled_refresh_loop(interval_seconds: int) -> None:
    _scheduler_state.update(
        {
            "enabled": True,
            "interval_seconds": interval_seconds,
            "last_status": "Starting",
            "last_error": "",
        }
    )
    while True:
        _scheduler_state["last_started_at"] = utc_now()
        _scheduler_state["last_status"] = "Running"
        _scheduler_state["last_error"] = ""
        try:
            result = pipeline_refresh()
            _scheduler_state["last_status"] = result.get("quality", {}).get("status", "Finished")
        except Exception as exc:  # noqa: BLE001 - background job records and keeps serving.
            _scheduler_state["last_status"] = "ERROR"
            _scheduler_state["last_error"] = str(exc)[:300]
            print(f"Scheduled refresh failed: {exc}", file=sys.stderr)
        finally:
            _scheduler_state["last_finished_at"] = utc_now()
        time.sleep(interval_seconds)


def serve(host: str, port: int, refresh_interval: int = 0) -> None:
    init_db()
    os.chdir(ROOT)
    httpd = ThreadingHTTPServer((host, port), SignalHandler)
    print(f"Signal360 server running at http://{host}:{port}")
    if refresh_interval > 0:
        thread = threading.Thread(
            target=scheduled_refresh_loop,
            args=(refresh_interval,),
            name="signal360-refresh-scheduler",
            daemon=True,
        )
        thread.start()
        print(f"Scheduled refresh enabled every {refresh_interval} seconds.")
    if _INSECURE_DEFAULT:
        print(
            "\n*** WARNING: SIGNAL360_ADMIN_TOKEN env var is not set. ***\n"
            "    Admin routes are using the insecure default token 'dev-admin-token'.\n"
            "    Set the variable before exposing this server on any network:\n"
            "      export SIGNAL360_ADMIN_TOKEN=<strong-random-token>\n",
            file=sys.stderr,
        )
    else:
        print(f"Admin token loaded from environment ({len(ADMIN_TOKEN)} chars).")
    httpd.serve_forever()


def main() -> None:
    parser = argparse.ArgumentParser(description="Signal360 MVP backend")
    subcommands = parser.add_subparsers(dest="command")
    subcommands.add_parser("init-db")
    subcommands.add_parser("seed")
    subcommands.add_parser("purge-demo")
    subcommands.add_parser("purge-stale")
    subcommands.add_parser("purge-low-value")
    subcommands.add_parser("repair-text")
    subcommands.add_parser("refresh-quality")
    subcommands.add_parser("refresh-classification")
    subcommands.add_parser("recluster")
    subcommands.add_parser("audit-quality")
    subcommands.add_parser("test-quality")
    refresh_parser = subcommands.add_parser("refresh")
    refresh_parser.add_argument("feeds", nargs="*", default=None)
    subcommands.add_parser("reset-live")
    subcommands.add_parser("export-seed")
    ingest_parser = subcommands.add_parser("ingest")
    ingest_parser.add_argument("feeds", nargs="*", default=DEFAULT_FEEDS)
    health_parser = subcommands.add_parser("check-sources")
    health_parser.add_argument("urls", nargs="*", default=DEFAULT_FEEDS)
    serve_parser = subcommands.add_parser("serve")
    serve_parser.add_argument("--host", default="127.0.0.1")
    serve_parser.add_argument("--port", type=int, default=8080)
    serve_parser.add_argument(
        "--refresh-interval",
        type=int,
        default=DEFAULT_REFRESH_INTERVAL_SECONDS,
        help="Run background refresh every N seconds while serving; 0 disables it.",
    )
    args = parser.parse_args()

    if args.command == "init-db":
        init_db()
    elif args.command == "export-seed":
        # Write data.js stories to seed.json so seed_from_static no longer needs
        # fragile regex-based JS parsing.
        data_path = ROOT / "data.js"
        text = data_path.read_text(encoding="utf-8")
        match = re.search(r"const stories = (\[.*\]);\s*$", text, re.S)
        if not match:
            sys.exit("ERROR: Could not locate stories array in data.js")
        jsonish = re.sub(r"([{,]\s*)([A-Za-z_][A-Za-z0-9_]*)\s*:", r'\1"\2":', match.group(1))
        (ROOT / "seed.json").write_text(jsonish, encoding="utf-8")
        print("seed.json written.")
    elif args.command == "seed":
        seed_from_static()
    elif args.command == "purge-demo":
        init_db()
        demo_ids = [
            "trade-policy",
            "rbi-credit",
            "weather-alert",
            "ai-policy",
            "global-oil",
        ]
        with connect() as conn:
            for table in ("timeline_events", "source_items", "editorial_reviews"):
                conn.execute(
                    f"delete from {table} where story_id in ({','.join('?' for _ in demo_ids)})",
                    demo_ids,
                )
            conn.execute(
                f"delete from stories where id in ({','.join('?' for _ in demo_ids)})",
                demo_ids,
            )
        print("Demo seed stories purged.")
    elif args.command == "purge-stale":
        print(json.dumps(purge_stale_stories(), indent=2))
    elif args.command == "purge-low-value":
        print(json.dumps(purge_low_value_stories(), indent=2))
    elif args.command == "repair-text":
        print(json.dumps(repair_story_text(), indent=2))
    elif args.command == "refresh-quality":
        print(json.dumps(refresh_story_quality_scores(), indent=2))
    elif args.command == "refresh-classification":
        print(json.dumps(refresh_classification(), indent=2))
    elif args.command == "recluster":
        print(json.dumps(recluster_stories(), indent=2))
    elif args.command == "audit-quality":
        print_quality_audit(audit_quality())
    elif args.command == "test-quality":
        result = test_quality()
        print_test_quality(result)
        if not result["ok"]:
            sys.exit(1)
    elif args.command == "refresh":
        print(json.dumps(pipeline_refresh(args.feeds), indent=2))
    elif args.command == "reset-live":
        init_db()
        with connect() as conn:
            conn.execute("delete from timeline_events")
            conn.execute("delete from source_items")
            conn.execute("delete from editorial_reviews")
            conn.execute("delete from stories")
        print("Live story tables reset.")
    elif args.command == "ingest":
        print(json.dumps(ingest(args.feeds), indent=2))
    elif args.command == "check-sources":
        print(json.dumps(check_source_health(args.urls), indent=2))
    elif args.command == "serve":
        serve(args.host, args.port, args.refresh_interval)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
