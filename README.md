# tgbot — X/Twitter → Telegram (multi-account)

Monitors one or more X accounts and forwards new **original** tweets (with photos/videos) to Telegram channels.

## Features

- **Multi-account** — watch many X users in one process
- **Keyword filter** — optional; leave empty to post everything
- **Media** — photos and videos with caption
- **Dedup** — per-account last-seen IDs (survives restarts if disk is persistent)
- **Multi-channel** — post to several Telegram chats

## Env vars

| Variable | Required | Description |
|----------|----------|-------------|
| `TWITTERAPI_KEY` | yes | Key from [twitterapi.io](https://twitterapi.io) |
| `TELEGRAM_BOT_TOKEN` | yes | From [@BotFather](https://t.me/BotFather) |
| `TELEGRAM_CHANNELS` | yes | Comma-separated `@channel` or chat ids |
| `X_USERNAMES` | yes | Comma-separated accounts **without** `@` |
| `KEYWORDS` | no | Comma-separated; tweet must contain at least one |
| `CHECK_INTERVAL` | no | Seconds between full polls (default `90`) |

### Examples

```bash
# Three football accounts → one channel
X_USERNAMES=tekkersfoot,SkySportsPL,goal
TELEGRAM_CHANNELS=@sky_sports_goals

# Only goal-related posts
KEYWORDS=goal,GOAL,scores,scored,BREAKING
```

## Local run

```bash
export TWITTERAPI_KEY=...
export TELEGRAM_BOT_TOKEN=...
export TELEGRAM_CHANNELS=@sky_sports_goals
export X_USERNAMES=tekkersfoot,SkySportsPL
pip install -r requirements.txt
python main.py
```

## Deploy on Railway

1. [railway.app](https://railway.app) → New Project → Deploy from GitHub → `Hod177/tgbot`
2. Service **Variables**:

| Name | Value |
|------|--------|
| `TWITTERAPI_KEY` | your key |
| `TELEGRAM_BOT_TOKEN` | BotFather token |
| `TELEGRAM_CHANNELS` | `@sky_sports_goals` |
| `X_USERNAMES` | `tekkersfoot,SkySportsPL,PremierLeague` |
| `CHECK_INTERVAL` | `90` |

3. **Start Command**: `python main.py`
4. Check **Logs** for:

```text
🐦 X → Telegram multi-account monitor
Accounts: @tekkersfoot, @SkySportsPL, ...
```

Make the bot **admin** of each Telegram channel.

## Notes

- Uses [twitterapi.io](https://twitterapi.io) (`user/last_tweets`). Respect their rate limits.
- Replies and pure retweets are skipped; quote-tweets with original text may still pass.
- On ephemeral disks, `last_seen.json` resets on redeploy (may re-send recent tweets once).

## License

MIT
