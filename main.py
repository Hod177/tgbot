import os
import json
import time
from datetime import datetime

import requests

# ==================== CONFIG (from Environment Variables) ====================
TWITTERAPI_KEY = os.getenv("TWITTERAPI_KEY")
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHANNELS = [
    ch.strip()
    for ch in os.getenv("TELEGRAM_CHANNELS", "@skysportsgoal,@skysportsgoalss").split(",")
    if ch.strip()
]
X_USERNAME = os.getenv("X_USERNAME", "tekkersfoot")
CHECK_INTERVAL = int(os.getenv("CHECK_INTERVAL", "90"))  # seconds
LAST_SEEN_FILE = os.getenv("LAST_SEEN_FILE", "last_seen.json")
# ============================================================================


def load_last_seen():
    """Return the last processed tweet ID as int, or None."""
    if not os.path.exists(LAST_SEEN_FILE):
        return None
    try:
        with open(LAST_SEEN_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        raw = data.get("last_id")
        return int(raw) if raw is not None else None
    except (OSError, json.JSONDecodeError, TypeError, ValueError) as e:
        print(f"Warning: could not load last_seen file: {e}")
        return None


def save_last_seen(tweet_id):
    """Persist the last processed tweet ID."""
    try:
        with open(LAST_SEEN_FILE, "w", encoding="utf-8") as f:
            json.dump({"last_id": int(tweet_id)}, f)
    except OSError as e:
        print(f"Warning: could not save last_seen file: {e}")


def get_latest_tweets():
    url = "https://api.twitterapi.io/twitter/user/last_tweets"
    headers = {"X-API-Key": TWITTERAPI_KEY}
    params = {
        "userName": X_USERNAME,
        "includeReplies": "false",
    }

    try:
        r = requests.get(url, headers=headers, params=params, timeout=25)
        r.raise_for_status()
        data = r.json()

        if data.get("status") != "success":
            print("API error:", data.get("msg"))
            return []

        return data.get("data", {}).get("tweets", []) or []
    except requests.RequestException as e:
        print(f"Error fetching tweets: {e}")
        return []


def is_original_tweet(tweet):
    if tweet.get("isReply") or tweet.get("inReplyToId"):
        return False
    if tweet.get("retweeted_tweet") or tweet.get("text", "").startswith("RT @"):
        return False
    return True


def _telegram_post(method, payload, timeout=25, retries=2):
    """POST to Telegram Bot API with basic retry and response checking."""
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/{method}"
    last_error = None

    for attempt in range(retries + 1):
        try:
            r = requests.post(url, json=payload, timeout=timeout)
            data = r.json() if r.content else {}

            if r.ok and data.get("ok"):
                return True, data

            # Telegram returned an error body
            description = data.get("description") or r.text
            last_error = f"HTTP {r.status_code}: {description}"

            # Don't retry permanent client errors (except 429)
            if r.status_code == 429:
                retry_after = int(r.headers.get("Retry-After", 5))
                print(f"Rate limited by Telegram, sleeping {retry_after}s...")
                time.sleep(retry_after)
                continue
            if 400 <= r.status_code < 500 and r.status_code != 429:
                break

        except requests.RequestException as e:
            last_error = str(e)

        if attempt < retries:
            time.sleep(1.5 * (attempt + 1))

    return False, last_error


def extract_media(tweet):
    """Return list of {type, url} for photos and videos."""
    media_list = []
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
            mp4s = [v for v in variants if v.get("content_type") == "video/mp4" and v.get("url")]
            if mp4s:
                best = max(mp4s, key=lambda x: x.get("bitrate") or 0)
                media_list.append({"type": "video", "url": best["url"]})

    return media_list


def send_to_telegram(tweet):
    text = tweet.get("text", "") or ""
    tweet_id = tweet.get("id")
    tweet_url = tweet.get("url") or f"https://x.com/{X_USERNAME}/status/{tweet_id}"

    caption = (
        f"<b>@{X_USERNAME}</b>\n\n"
        f"{text}\n\n"
        f"🔗 <a href='{tweet_url}'>View on X</a>"
    )
    # Telegram caption limit is 1024 characters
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

                # Send remaining media without caption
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
                print(f"✅ Sent to {channel}")
            else:
                print(f"❌ Failed to send to {channel}: {result}")

        except Exception as e:
            print(f"❌ Unexpected error sending to {channel}: {e}")


def main():
    print(f"🚀 Starting monitor for @{X_USERNAME}")
    print(f"Channels: {TELEGRAM_CHANNELS}")
    print(f"Check every {CHECK_INTERVAL} seconds")

    if not TWITTERAPI_KEY or not TELEGRAM_BOT_TOKEN:
        print("❌ Missing TWITTERAPI_KEY or TELEGRAM_BOT_TOKEN environment variables")
        return

    last_id = load_last_seen()
    if last_id is not None:
        print(f"Resuming from tweet ID: {last_id}")

    while True:
        try:
            tweets = get_latest_tweets()

            new_tweets = []
            for t in tweets:
                if not is_original_tweet(t):
                    continue
                try:
                    tid = int(t["id"])
                except (KeyError, TypeError, ValueError):
                    continue

                # Tweets are expected newest-first. Stop once we hit an already-seen ID.
                if last_id is not None and tid <= last_id:
                    break
                new_tweets.append(t)

            # Process oldest → newest so last_seen advances correctly
            for tweet in reversed(new_tweets):
                tid = int(tweet["id"])
                print(f"\n📨 New original tweet: {tid}")
                send_to_telegram(tweet)
                save_last_seen(tid)
                last_id = tid
                time.sleep(1.5)

            if not new_tweets:
                print(f"[{datetime.now().strftime('%H:%M:%S')}] No new original tweets")

        except Exception as e:
            print(f"Error in main loop: {e}")

        time.sleep(CHECK_INTERVAL)


if __name__ == "__main__":
    main()
