#!/usr/bin/env python3
"""
X/Twitter → Telegram multi-account monitor

Watches one or more X accounts and posts new original tweets
(with media) to one or more Telegram channels.

Env:
  TWITTERAPI_KEY       — from twitterapi.io
  TELEGRAM_BOT_TOKEN   — BotFather token
  TELEGRAM_CHANNELS    — comma-separated @channels or chat ids
  X_USERNAMES          — comma-separated accounts (no @)
  KEYWORDS             — optional, comma-separated; empty = all tweets
  CHECK_INTERVAL       — seconds between polls (default 90)
  LAST_SEEN_FILE       — state file (default last_seen.json)
"""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from typing import Any

import requests

# ==================== CONFIG ====================
TWITTERAPI_KEY = os.getenv("TWITTERAPI_KEY", "").strip()
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHANNELS = [
    ch.strip()
    for ch in os.getenv("TELEGRAM_CHANNELS", "").split(",")
    if ch.strip()
]

# Multi-account: "user1,user2,user3" (no @)
_raw_users = os.getenv("X_USERNAMES", "") or os.getenv("X_USERNAME", "tekkersfoot")
X_USERNAMES = [u.strip().lstrip("@") for u in _raw_users.split(",") if u.strip()]

# Optional keyword filter (case-insensitive). Empty = post everything.
KEYWORDS = [
    k.strip().lower()
    for k in os.getenv("KEYWORDS", "").split(",")
    if k.strip()
]

CHECK_INTERVAL = int(os.getenv("CHECK_INTERVAL", "90"))
LAST_SEEN_FILE = os.getenv("LAST_SEEN_FILE", "last_seen.json")
# ================================================


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%H:%M:%S UTC")


def load_last_seen() -> dict[str, int]:
    """Per-username last tweet id."""
    if not os.path.exists(LAST_SEEN_FILE):
        return {}
    try:
        with open(LAST_SEEN_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and "last_id" in data and len(X_USERNAMES) == 1:
            # migrate old single-id format
            return {X_USERNAMES[0]: int(data["last_id"])}
        out: dict[str, int] = {}
        for k, v in (data or {}).items():
            try:
                out[str(k).lstrip("@")] = int(v)
            except (TypeError, ValueError):
                continue
        return out
    except (OSError, json.JSONDecodeError, TypeError, ValueError) as e:
        print(f"[{utc_now()}] Warning: could not load last_seen: {e}")
        return {}


def save_last_seen(state: dict[str, int]) -> None:
    try:
        with open(LAST_SEEN_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f)
    except OSError as e:
        print(f"[{utc_now()}] Warning: could not save last_seen: {e}")


def get_latest_tweets(username: str) -> list[dict[str, Any]]:
    url = "https://api.twitterapi.io/twitter/user/last_tweets"
    headers = {"X-API-Key": TWITTERAPI_KEY}
    params = {
        "userName": username,
        "includeReplies": "false",
    }
    try:
        r = requests.get(url, headers=headers, params=params, timeout=25)
        r.raise_for_status()
        data = r.json()
        if data.get("status") != "success":
            print(f"[{utc_now()}] API error for @{username}: {data.get('msg')}")
            return []
        return data.get("data", {}).get("tweets", []) or []
    except requests.RequestException as e:
        print(f"[{utc_now()}] Error fetching @{username}: {e}")
        return []


def is_original_tweet(tweet: dict[str, Any]) -> bool:
    if tweet.get("isReply") or tweet.get("inReplyToId"):
        return False
    if tweet.get("retweeted_tweet") or (tweet.get("text") or "").startswith("RT @"):
        return False
    return True


def matches_keywords(text: str) -> bool:
    if not KEYWORDS:
        return True
    lower = (text or "").lower()
    return any(k in lower for k in KEYWORDS)


def _telegram_post(
    method: str, payload: dict[str, Any], timeout: int = 25, retries: int = 2
) -> tuple[bool, Any]:
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/{method}"
    last_error: Any = None
    for attempt in range(retries + 1):
        try:
            r = requests.post(url, json=payload, timeout=timeout)
            data = r.json() if r.content else {}
            if r.ok and data.get("ok"):
                return True, data
            description = data.get("description") or r.text
            last_error = f"HTTP {r.status_code}: {description}"
            if r.status_code == 429:
                retry_after = int(r.headers.get("Retry-After", 5))
                print(f"[{utc_now()}] Telegram rate limit, sleep {retry_after}s")
                time.sleep(retry_after)
                continue
            if 400 <= r.status_code < 500 and r.status_code != 429:
                break
        except requests.RequestException as e:
            last_error = str(e)
        if attempt < retries:
            time.sleep(1.5 * (attempt + 1))
    return False, last_error


def extract_media(tweet: dict[str, Any]) -> list[dict[str, str]]:
    media_list: list[dict[str, str]] = []
    extended = tweet.get("extendedEntities") or tweet.get("entities") or {}
    media = extended.get("media", []) or []
    for m in media:
        media_type = m.get("type")
        if media_type == "photo":
            url = m.get("media_url_https") or m.get("media_url")
            if url:
                media_list.append({"type": "photo", "url": url})
        elif media_type in ("video", "animated_gif"):
            variants = (m.get("video_info") or {}).get("variants", []) or []
            mp4s = [
                v
                for v in variants
                if v.get("content_type") == "video/mp4" and v.get("url")
            ]
            if mp4s:
                best = max(mp4s, key=lambda x: x.get("bitrate") or 0)
                media_list.append({"type": "video", "url": best["url"]})
    return media_list


def send_to_telegram(username: str, tweet: dict[str, Any]) -> None:
    text = tweet.get("text", "") or ""
    tweet_id = tweet.get("id")
    tweet_url = tweet.get("url") or f"https://x.com/{username}/status/{tweet_id}"

    caption = (
        f"<b>@{username}</b>\n\n"
        f"{text}\n\n"
        f"🔗 <a href='{tweet_url}'>View on X</a>"
    )
    if len(caption) > 1024:
        caption = caption[:1020] + "…"

    media_list = extract_media(tweet)

    for channel in TELEGRAM_CHANNELS:
        try:
            if not media_list:
                ok, result = _telegram_post(
                    "sendMessage",
                    {
                        "chat_id": channel,
                        "text": caption,
                        "parse_mode": "HTML",
                        "disable_web_page_preview": False,
                    },
                    timeout=15,
                )
            else:
                first = media_list[0]
                if first["type"] == "photo":
                    ok, result = _telegram_post(
                        "sendPhoto",
                        {
                            "chat_id": channel,
                            "photo": first["url"],
                            "caption": caption,
                            "parse_mode": "HTML",
                        },
                        timeout=25,
                    )
                else:
                    ok, result = _telegram_post(
                        "sendVideo",
                        {
                            "chat_id": channel,
                            "video": first["url"],
                            "caption": caption,
                            "parse_mode": "HTML",
                        },
                        timeout=40,
                    )
                for m in media_list[1:]:
                    if m["type"] == "photo":
                        _telegram_post(
                            "sendPhoto",
                            {"chat_id": channel, "photo": m["url"]},
                            timeout=20,
                        )
                    else:
                        _telegram_post(
                            "sendVideo",
                            {"chat_id": channel, "video": m["url"]},
                            timeout=30,
                        )

            if ok:
                print(f"[{utc_now()}] ✅ @{username} → {channel}")
            else:
                print(f"[{utc_now()}] ❌ @{username} → {channel}: {result}")
        except Exception as e:
            print(f"[{utc_now()}] ❌ Unexpected error → {channel}: {e}")


def process_user(username: str, last_seen: dict[str, int]) -> None:
    tweets = get_latest_tweets(username)
    last_id = last_seen.get(username)

    new_tweets: list[dict[str, Any]] = []
    for t in tweets:
        if not is_original_tweet(t):
            continue
        try:
            tid = int(t["id"])
        except (KeyError, TypeError, ValueError):
            continue
        if last_id is not None and tid <= last_id:
            break
        if not matches_keywords(t.get("text") or ""):
            continue
        new_tweets.append(t)

    for tweet in reversed(new_tweets):
        tid = int(tweet["id"])
        print(f"[{utc_now()}] 📨 @{username} new tweet: {tid}")
        send_to_telegram(username, tweet)
        last_seen[username] = tid
        save_last_seen(last_seen)
        time.sleep(1.2)

    if not new_tweets:
        print(f"[{utc_now()}] @{username}: no new original tweets")


def main() -> None:
    print("=" * 56)
    print("🐦 X → Telegram multi-account monitor")
    print("=" * 56)
    print(f"Accounts: {', '.join('@' + u for u in X_USERNAMES) or '(none)'}")
    print(f"Channels: {TELEGRAM_CHANNELS or '(none)'}")
    print(f"Keywords: {KEYWORDS or '(all tweets)'}")
    print(f"Poll every {CHECK_INTERVAL}s")
    print("=" * 56)

    if not TWITTERAPI_KEY or not TELEGRAM_BOT_TOKEN:
        print("❌ Set TWITTERAPI_KEY and TELEGRAM_BOT_TOKEN")
        return
    if not X_USERNAMES:
        print("❌ Set X_USERNAMES (comma-separated, no @)")
        return
    if not TELEGRAM_CHANNELS:
        print("❌ Set TELEGRAM_CHANNELS")
        return

    last_seen = load_last_seen()
    print(f"Loaded last_seen for {len(last_seen)} account(s)")

    while True:
        try:
            for username in X_USERNAMES:
                process_user(username, last_seen)
                time.sleep(1.0)  # be kind to twitterapi.io between users
        except Exception as e:
            print(f"[{utc_now()}] Error in main loop: {e}")
        time.sleep(CHECK_INTERVAL)


if __name__ == "__main__":
    main()
