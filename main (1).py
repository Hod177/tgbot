import requests
import time
import json
import os
import html
from datetime import datetime

# ==================== CONFIG (from Environment Variables) ====================
TWITTERAPI_KEY = os.getenv("TWITTERAPI_KEY")
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHANNELS = [c.strip() for c in os.getenv("TELEGRAM_CHANNELS", "@skysportsgoal,@skysportsgoalss").split(",") if c.strip()]
X_USERNAME = os.getenv("X_USERNAME", "tekkersfoot")
CHECK_INTERVAL = int(os.getenv("CHECK_INTERVAL", "90"))   # seconds
LAST_SEEN_FILE = os.getenv("LAST_SEEN_FILE", "last_seen.json")
MAX_ATTEMPTS = 5          # give up on a post for one channel after this many tries
CAPTION_LIMIT = 1024
MESSAGE_LIMIT = 4096
# ============================================================================

def load_state():
    """Return {channel: last_sent_id}. Also reads the old {"last_id": ...} format."""
    try:
        with open(LAST_SEEN_FILE) as f:
            data = json.load(f)
        if "channels" in data:
            return data["channels"]
        if data.get("last_id"):
            return {c: str(data["last_id"]) for c in TELEGRAM_CHANNELS}
    except FileNotFoundError:
        pass
    except Exception as e:
        print(f"Could not read {LAST_SEEN_FILE}: {e}")
    return {}

def save_state(state):
    tmp = LAST_SEEN_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump({"channels": state}, f)
    os.replace(tmp, LAST_SEEN_FILE)

def get_latest_tweets():
    url = "https://api.twitterapi.io/twitter/user/last_tweets"
    headers = {"X-API-Key": TWITTERAPI_KEY}
    params = {"userName": X_USERNAME, "includeReplies": "false"}
    try:
        r = requests.get(url, headers=headers, params=params, timeout=25)
        r.raise_for_status()
        data = r.json()
        if data.get("status") != "success":
            print("API error:", data.get("msg"))
            return []
        return data.get("data", {}).get("tweets", [])
    except Exception as e:
        print(f"Error fetching tweets: {e}")
        return []

def is_original_tweet(tweet):
    if tweet.get("isReply") or tweet.get("inReplyToId"):
        return False
    if tweet.get("retweeted_tweet") or tweet.get("text", "").startswith("RT @"):
        return False
    return True

def length(s):
    """Length the way Telegram counts it (UTF-16 units)."""
    return len(s.encode("utf-16-le")) // 2

def shorten(s, limit):
    if length(s) <= limit:
        return s
    while length(s) > limit - 1:
        s = s[:-1]
    return s + "…"

def get_media(tweet):
    extended = tweet.get("extendedEntities") or tweet.get("entities") or {}
    result = []
    for m in extended.get("media", []):
        if m.get("type") == "photo" and m.get("media_url_https"):
            result.append(("photo", m["media_url_https"]))
        elif m.get("type") in ("video", "animated_gif"):
            mp4s = [v for v in m.get("video_info", {}).get("variants", [])
                    if v.get("content_type") == "video/mp4"]
            if mp4s:
                result.append(("video", max(mp4s, key=lambda x: x.get("bitrate", 0))["url"]))
    return result

def telegram(method, payload):
    """Call Telegram. Return True only if Telegram accepted the request."""
    for _ in range(3):
        try:
            r = requests.post(f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/{method}",
                              json=payload, timeout=40)
            data = r.json()
        except Exception as e:
            # Do not print e: it can contain the URL, which holds the bot token.
            print(f"❌ {method} request failed: {type(e).__name__}")
            return False
        if data.get("ok"):
            return True
        wait = data.get("parameters", {}).get("retry_after")
        if not wait:
            print(f"❌ {method} rejected: {data.get('description')}")
            return False
        time.sleep(wait + 1)
    return False

def send_to_channel(tweet, channel):
    raw = html.unescape(tweet.get("text", ""))
    url = tweet.get("url") or f"https://x.com/{X_USERNAME}/status/{tweet['id']}"
    header = f"<b>@{html.escape(X_USERNAME)}</b>"
    link = f"🔗 <a href='{html.escape(url)}'>View on X</a>"
    room = len(X_USERNAME) + len("@\n\n\n\n🔗 View on X") + 2

    def build(limit):
        return f"{header}\n\n{html.escape(shorten(raw, limit - room))}\n\n{link}"

    def send_text():
        return telegram("sendMessage", {"chat_id": channel, "text": build(MESSAGE_LIMIT), "parse_mode": "HTML"})

    media = get_media(tweet)
    if not media:
        return send_text()

    fits = length(raw) <= CAPTION_LIMIT - room
    kind, media_url = media[0]
    sent = telegram("send" + kind.title(), {
        "chat_id": channel, kind: media_url, "parse_mode": "HTML",
        "caption": build(CAPTION_LIMIT) if fits else f"{header}\n\n{link}"})
    if not sent:
        return send_text()   # e.g. video too large: at least send text and link

    if not fits:
        send_text()
    for kind, media_url in media[1:]:
        telegram("send" + kind.title(), {"chat_id": channel, kind: media_url})
    return True

def process(tweets, state, attempts):
    originals = sorted((t for t in tweets if is_original_tweet(t)), key=lambda t: int(t["id"]))
    if not originals:
        return

    # First run for a channel: remember the newest post, send nothing old.
    for channel in TELEGRAM_CHANNELS:
        if channel not in state:
            state[channel] = str(originals[-1]["id"])
            print(f"First run for {channel}: waiting for new posts")
            save_state(state)

    for channel in TELEGRAM_CHANNELS:
        for tweet in originals:
            tweet_id = str(tweet["id"])
            if int(tweet_id) <= int(state[channel]):
                continue
            key = (channel, tweet_id)
            if send_to_channel(tweet, channel):
                print(f"✅ Sent {tweet_id} to {channel}")
            else:
                attempts[key] = attempts.get(key, 0) + 1
                if attempts[key] < MAX_ATTEMPTS:
                    break   # retry next check, keeping posts in order
                print(f"Giving up on {tweet_id} for {channel}")
            state[channel] = tweet_id
            save_state(state)
            time.sleep(1.5)

def main():
    print(f"🚀 Starting monitor for @{X_USERNAME}")
    print(f"Channels: {TELEGRAM_CHANNELS}")
    print(f"Check every {CHECK_INTERVAL} seconds")

    if not TWITTERAPI_KEY or not TELEGRAM_BOT_TOKEN:
        print("❌ Missing TWITTERAPI_KEY or TELEGRAM_BOT_TOKEN environment variables")
        return

    state, attempts = load_state(), {}
    while True:
        try:
            process(get_latest_tweets(), state, attempts)
            print(f"[{datetime.now().strftime('%H:%M:%S')}] Check complete")
        except Exception as e:
            print(f"Error in main loop: {type(e).__name__}: {e}")
        time.sleep(CHECK_INTERVAL)

if __name__ == "__main__":
    main()
