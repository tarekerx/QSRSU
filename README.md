![QSRSU](docs/banner.png)

# QSRSU

The Telegram bot that solves your quiz questions.

![QSRSU](docs/screenshots/hero.png)

## Screenshots

### Telegram bot

![Telegram bot conversation](docs/screenshots/telegram.png)

*Send a photo; the bot replies with the transcription, then the correct answer and explanation.*

### Dashboard

![QSRSU dashboard](docs/screenshots/dashboard.png)

*The archive: question cards, the original photo, options, and a reveal-answer panel.*

## The problem

Studying for exams like the SAT and ACT means a lot of practice questions, and I used to screenshot every one I got wrong so I could review it later. That system had two holes: no way to tell a genuinely tricky question from a careless mistake, and no answer attached, so I had to search for it again. QSRSU fixes the missing-answer half. Send a photo of the question to a Telegram bot; it transcribes the question and choices, solves it, explains the answer, and stores everything for review on a dashboard.

## What you get

- **Snap, don't type.** Send a photo in Telegram. There is no form to fill in.
- **Solved and explained, not just stored.** An LLM solves the question and writes the explanation.
- **Every question, kept.** Each one lands in SQLite and shows up on the FastAPI dashboard with its original photo.
- **Runs on your own machine.** An old Ubuntu laptop is enough. You bring a Groq key and a Gemini key; there is no server to rent.
- **Math stays readable.** Transcription keeps LaTeX, and the dashboard renders formulas with KaTeX.

## How it works

One photo runs the whole pipeline: Telegram bot → vision transcription → LLM solving → SQLite → FastAPI dashboard. The bot creates the database row before it downloads the image, so a question and its photo share one id. Groq's `qwen/qwen3.8-27b` reads the photo; Gemini `gemini-3.5-flash-lite` solves the text; the dashboard only reads what the bot wrote.

**TODO:** the tricky-vs-careless half is not wired up yet. The transcriber still captures `user_answer`, but the bot does not store or compare it, and `ai/solver.py` does not grade. See [JOURNEY.md](JOURNEY.md).

## Run it locally

### 1. Clone and create a virtual environment

```bash
git clone https://github.com/tarekerx/QSRSU.git
cd QSRSU
```

| Platform | Create | Activate |
|---|---|---|
| Windows (PowerShell) | `python -m venv venv` | `venv\Scripts\Activate.ps1` |
| macOS / Linux | `python3 -m venv venv` | `source venv/bin/activate` |

Then install the pinned dependencies:

```bash
python -m pip install --upgrade pip
pip install -r requirements.txt
```

`requirements.txt` in the repo root is the only dependency list. I tested on Python 3.12 (laptop) and 3.14 (server); the file does not pin a Python version.

### 2. Create `.env` in the project root

```ini
# Required. @BotFather on Telegram → /newbot
TELEGRAM_BOT_TOKEN=

# Required. https://console.groq.com/keys — photo transcription
GROQ_API_KEY=

# Required. https://aistudio.google.com/apikey — solving
GEMINI_API_KEY=

# Optional. Defaults shown. Both processes must point at the same database.
DB_PATH=qsrsu.db

# Optional. Default shown. Photos are saved to images/<question_id>.jpg.
IMAGE_DIR=images

# Optional. Defaults shown. Open the dashboard at http://127.0.0.1:8000.
DASHBOARD_HOST=127.0.0.1
DASHBOARD_PORT=8000
```

### 3. Start the bot and the dashboard

Run each command in its own terminal, from the project root, with the virtual environment active.

| Process | Command | Listens |
|---|---|---|
| Bot | `python -m bot.main` | outbound only |
| Dashboard | `python -m dashboard.server` | `127.0.0.1:8000` |

Open [http://127.0.0.1:8000](http://127.0.0.1:8000), then send a photo of a multiple-choice question to your bot.

Run the bot as a module, not as `python bot/main.py`. The script form fails with `ModuleNotFoundError: No module named 'bot'`.

## Host it on an Ubuntu server

This is the setup I run: an old Ubuntu laptop, two systemd services, and Tailscale Funnel in front of the dashboard. My router cannot forward ports, so nothing here asks it to.

### 1. Copy the project and fill the placeholders

On your laptop, in Git Bash, at the repo root:

```bash
bash deployment/configure.sh
tar --exclude-from=deployment/exclude.txt -czf - . \
  | ssh YOUR_USER@YOUR_SERVER_IP 'mkdir -p ~/quiz-grader && tar -xzf - -C ~/quiz-grader'
```

`configure.sh` asks for the Linux user, the server address, and an optional DuckDNS subdomain, then fills `deployment/push.sh`, both `.service` files, and `deployment/Caddyfile`. It leaves `.env` alone.

### 2. Install the dependencies

```bash
ssh YOUR_USER@YOUR_SERVER_IP
sudo apt update
sudo apt install -y python3-venv python3-pip sqlite3
cd ~/quiz-grader
python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt
```

### 3. Create `.env` and lock it down

```bash
cd ~/quiz-grader
cp deployment/.env.example .env
nano .env
chmod 600 .env
```

Use the same seven variables as local. `DB_PATH` and `IMAGE_DIR` must be absolute and identical for both services:

```ini
DB_PATH=/home/YOUR_USER/quiz-grader/qsrsu.db
IMAGE_DIR=/home/YOUR_USER/quiz-grader/images
```

Secrets handling:

- `.env` is gitignored and excluded from `deployment/exclude.txt`, so it is never committed or copied from the laptop.
- `chmod 600` means only your user can read it.
- `bot/config.py` and `dashboard/server.py` load `.env` themselves; the systemd units do **not** use `EnvironmentFile=`.

### 4. Install the systemd services

```bash
sudo cp deployment/quiz-grader-bot.service deployment/quiz-grader-dashboard.service \
  /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now quiz-grader-bot quiz-grader-dashboard
```

Both units run as `YOUR_USER` from `/home/YOUR_USER/quiz-grader` and start `.venv/bin/python -m bot.main` and `.venv/bin/python -m dashboard.server`. `enable --now` starts them today and at every boot; `Restart=always` brings them back after a crash.

Check them:

```bash
systemctl is-active quiz-grader-bot quiz-grader-dashboard
systemctl is-enabled quiz-grader-bot quiz-grader-dashboard
```

### 5. Publish the dashboard with Tailscale Funnel

```bash
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up
sudo tailscale funnel --bg 8000
sudo tailscale funnel status
```

`tailscale up` prints a login link. `funnel status` prints the public HTTPS URL, which looks like `https://<machine>.<tailnet>.ts.net`. Tailscale terminates TLS, so there is no certificate to renew and no port to forward.

Funnel is public. To answer only devices on your own tailnet:

```bash
sudo tailscale funnel --bg off
sudo tailscale serve --bg 8000
```

### 6. Keep the Telegram bot reachable

The bot never listens for inbound traffic. `application.run_polling(bootstrap_retries=-1)` in `bot/main.py` makes it dial out to Telegram; the Funnel only serves the dashboard. Check it with:

```bash
systemctl is-active quiz-grader-bot
sudo journalctl -u quiz-grader-bot -f
```

No webhook, no public URL, and no second Funnel are needed.

### 7. Caddy and DuckDNS

`deployment/Caddyfile` is a reverse proxy with Caddy's automatic HTTPS for `YOUR_SUBDOMAIN.duckdns.org`. It needs Caddy to receive TCP 80/443 from the internet. My router cannot do that, so Caddy is disabled on my server and **not** in the live path; Tailscale Funnel terminates HTTPS instead.

The DuckDNS updater is kept for the Caddy path; the live site does not use it. To run it anyway:

```bash
cd ~/quiz-grader
cp deployment/duckdns-update.example.sh deployment/duckdns-update.sh
nano deployment/duckdns-update.sh
chmod 700 deployment/duckdns-update.sh
crontab -e
```

Put the token from [duckdns.org](https://www.duckdns.org/) and your subdomain in the script, then add this line to the crontab:

```cron
*/5 * * * * /home/YOUR_USER/quiz-grader/deployment/duckdns-update.sh
```

TODO: the repo has no Caddy install script; the live site does not depend on Caddy.

### 8. Verify the deployment

```bash
systemctl is-active quiz-grader-bot quiz-grader-dashboard tailscaled
systemctl is-enabled quiz-grader-bot quiz-grader-dashboard
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8000
```

Expect `active` three times, `enabled` twice, and `200`. Then open the Funnel URL from a phone with Wi-Fi off, send a photo to the bot, and reload the dashboard. The new question should be there.

### 9. Deploy an update

From your laptop, at the repo root:

```bash
bash deployment/push.sh
```

On the server, back up the database before schema changes:

```bash
sqlite3 ~/quiz-grader/qsrsu.db ".backup '/home/YOUR_USER/qsrsu-pre-update.db'"
```

`init_db()` creates missing tables but never alters existing ones.

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Bot works, then drops; `[Errno -2] Name or service not known` | The laptop's internet was in power-saver mode, or Wi-Fi power management cut the connection | Disable power saving and Wi-Fi power management. `Restart=always` recovers crashes, not suspend. |
| Dashboard returns `200` locally but the public URL is dead | The router has no port forwarding, so Caddy and Let's Encrypt cannot receive traffic | Use Tailscale Funnel (`sudo tailscale funnel --bg 8000`), not Caddy. |
## A learning project

Nothing here is for sale. I wanted a better way to review my SAT/ACT mistakes, and I wanted to learn how a bot, a database, and a dashboard fit together. Every dead end — the local vision model that would not install, the second bot instance, the router without port forwarding — is written down in [JOURNEY.md](JOURNEY.md). Use it, fork it, or read the journal and build your own.

## Documentation

- [JOURNEY.md](JOURNEY.md) — the build journal: decisions, mistakes, and what I would do differently.
- [deployment/DEPLOY.md](deployment/DEPLOY.md) — full server rebuild, verification order, and day-two operations.
- [deployment/Caddyfile](deployment/Caddyfile) — the retired Caddy config.
- [deployment/.env.example](deployment/.env.example) — all seven variables with placeholders.
- TODO: `docs/` is not in the repo yet. Add `docs/banner.png` and the screenshots under `docs/screenshots/` before publishing.

## License

MIT. See [LICENSE](LICENSE).
