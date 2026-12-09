import requests
import time
import json
import os
from datetime import datetime

# ==================== CONFIG (from Environment Variables) ====================
TWITTERAPI_KEY = os.getenv("TWITTERAPI_KEY")
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHANNELS = os.getenv("TELEGRAM_CHANNELS", "@skysportsgoal,@skysportsgoalss").split(",")
X_USERNAME = os.getenv("X_USERNAME", "tekkersfoot")
CHECK_INTERVAL = int(os.getenv("CHECK_INTERVAL", "90"))   # seconds
LAST_SEEN_FILE = "last_seen.json"
# ============================================================================

def load_last_seen():
    if os.path.exists(LAST_SEEN_FILE):
        try:
            with open(LAST_SEEN_FILE, "r") as f:
                return json.load(f).get("last_id")
        except:
            return None
    return None

def save_last_seen(tweet_id):
    with open(LAST_SEEN_FILE, "w") as f:
        json.dump({"last_id": tweet_id}, f)

def get_latest_tweets():
    url = "https://api.twitterapi.io/twitter/user/last_tweets"
    headers = {"X-API-Key": TWITTERAPI_KEY}
    params = {
        "userName": X_USERNAME,
        "includeReplies": "false"
    }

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

def send_to_telegram(tweet):
    text = tweet.get("text", "")
    tweet_url = tweet.get("url") or f"https://x.com/{X_USERNAME}/status/{tweet['id']}"

    caption = f"<b>@{X_USERNAME}</b>\n\n{text}\n\n🔗 <a href='{tweet_url}'>View on X</a>"

    media_list = []
    extended = tweet.get("extendedEntities") or tweet.get("entities") or {}
    media = extended.get("media", [])

    for m in media:
        media_type = m.get("type")
        if media_type == "photo":
            media_list.append({"type": "photo", "url": m.get("media_url_https")})
        elif media_type in ["video", "animated_gif"]:
            variants = m.get("video_info", {}).get("variants", [])
            mp4s = [v for v in variants if v.get("content_type") == "video/mp4"]
            if mp4s:
                best = max(mp4s, key=lambda x: x.get("bitrate", 0))
                media_list.append({"type": "video", "url": best["url"]})

    for channel in TELEGRAM_CHANNELS:
        channel = channel.strip()
        try:
            if not media_list:
                requests.post(
                    f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
                    json={
                        "chat_id": channel,
                        "text": caption,
                        "parse_mode": "HTML",
                        "disable_web_page_preview": False
                    },
                    timeout=15
                )
            else:
                first = media_list[0]
                if first["type"] == "photo":
                    requests.post(
                        f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendPhoto",
                        json={
                            "chat_id": channel,
                            "photo": first["url"],
                            "caption": caption,
                            "parse_mode": "HTML"
                        },
                        timeout=25
                    )
                else:
                    requests.post(
                        f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendVideo",
                        json={
                            "chat_id": channel,
                            "video": first["url"],
                            "caption": caption,
                            "parse_mode": "HTML"
                        },
                        timeout=40
                    )

                for m in media_list[1:]:
                    if m["type"] == "photo":
                        requests.post(
                            f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendPhoto",
                            json={"chat_id": channel, "photo": m["url"]},
                            timeout=20
                        )
                    else:
                        requests.post(
                            f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendVideo",
                            json={"chat_id": channel, "video": m["url"]},
                            timeout=30
                        )

            print(f"✅ Sent to {channel}")
        except Exception as e:
            print(f"❌ Failed to send to {channel}: {e}")

def main():
    print(f"🚀 Starting monitor for @{X_USERNAME}")
    print(f"Channels: {TELEGRAM_CHANNELS}")
    print(f"Check every {CHECK_INTERVAL} seconds")

    if not TWITTERAPI_KEY or not TELEGRAM_BOT_TOKEN:
        print("❌ Missing TWITTERAPI_KEY or TELEGRAM_BOT_TOKEN environment variables")
        return

    last_id = load_last_seen()

    while True:
        try:
            tweets = get_latest_tweets()

            new_tweets = []
            for t in tweets:
                if not is_original_tweet(t):
                    continue
                if last_id and str(t["id"]) <= str(last_id):
                    break
                new_tweets.append(t)

            for tweet in reversed(new_tweets):
                print(f"\n📨 New original tweet: {tweet['id']}")
                send_to_telegram(tweet)
                save_last_seen(tweet["id"])
                last_id = tweet["id"]
                time.sleep(1.5)

            if not new_tweets:
                print(f"[{datetime.now().strftime('%H:%M:%S')}] No new original tweets")

        except Exception as e:
            print(f"Error in main loop: {e}")

        time.sleep(CHECK_INTERVAL)

if __name__ == "__main__":
    main()
