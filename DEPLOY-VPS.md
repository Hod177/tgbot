# Deploy tgbot on any Linux VPS

## Docker Compose

```bash
git clone https://github.com/Hod177/tgbot.git && cd tgbot
mkdir -p data
cp .env.example .env && nano .env
docker compose up -d --build
docker compose logs -f
```

## systemd

```bash
sudo useradd -r -m -d /opt/tgbot -s /bin/bash bot || true
sudo git clone https://github.com/Hod177/tgbot.git /opt/tgbot
cd /opt/tgbot
sudo -u bot python3 -m venv .venv
sudo -u bot .venv/bin/pip install -r requirements.txt
sudo -u bot cp .env.example .env && sudo -u bot nano .env
sudo cp deploy/tgbot.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now tgbot
sudo journalctl -u tgbot -f
```

Required env: `TWITTERAPI_KEY`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHANNELS`, `X_USERNAMES`.
