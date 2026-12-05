# Deploying QSRSU to a home Ubuntu server

Rebuild guide from a clean Ubuntu machine. Every command here was actually run and
verified from a phone on mobile data.

## What runs where

```
phone / laptop ──HTTPS──▶ Tailscale edge ──outbound tunnel──▶ <server>:8000
                                                                    │
                                          bot ──▶ qsrsu.db ◀────────┘
```

| piece | what it is | listens on |
|---|---|---|
| `quiz-grader-bot` | Telegram bot, writes questions | outbound only |
| `quiz-grader-dashboard` | FastAPI + pages | `127.0.0.1:8000` |
| `tailscaled` | tunnel + TLS certificate | outbound only |
| `qsrsu.db` + `images/` | the only irreplaceable data | disk |

`deployment/` holds the files that must exist on the server. Nothing secret is in it.

## 0. Fill the placeholders

Every shipped file uses placeholders instead of real details, so the repo can be
published. Replace them once:

```bash
bash deployment/configure.sh
```

It asks for three values and writes them into the Caddyfile, `push.sh` and both
unit files. `DEPLOY.md` and `.env.example` keep placeholders on purpose.

| placeholder | example | meaning |
|---|---|---|
| `YOUR_USER` | `ubuntu` | Linux account the services run as |
| `YOUR_SERVER_IP` | `192.168.1.50` | LAN address or hostname of the server |
| `YOUR_SUBDOMAIN` | `myname` | DuckDNS subdomain, only for the optional Caddy path |

`git restore deployment/` puts the placeholders back, so the files stay publishable.

## 1. Copy the project

Run from the laptop, in Git Bash, at the repo root:

```bash
tar --exclude-from=deployment/exclude.txt -czf - . \
  | ssh YOUR_USER@YOUR_SERVER_IP 'mkdir -p ~/quiz-grader && tar -xzf - -C ~/quiz-grader'
```

One stream: tar builds the archive, ssh carries it, the remote tar unpacks it. `exclude.txt` keeps out `.env`, databases, images and virtualenvs.

## 2. Build the virtualenv

```bash
sudo apt update && sudo apt install -y python3-venv python3-pip
cd ~/quiz-grader
python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt
```

The root `requirements.txt` is the single lock file — there is no second copy in `deployment/`, so the two can never drift apart.

## 3. Create `.env` by hand

```bash
nano ~/quiz-grader/.env
chmod 600 ~/quiz-grader/.env
```

Start from `deployment/.env.example` and paste real keys. `.env` is never copied from the laptop and never committed — `600` means only your user can read it.

Required values:

```bash
TELEGRAM_BOT_TOKEN=...
GROQ_API_KEY=...
GEMINI_API_KEY=...
DB_PATH=/home/YOUR_USER/quiz-grader/qsrsu.db
IMAGE_DIR=/home/YOUR_USER/quiz-grader/images
DASHBOARD_HOST=127.0.0.1
DASHBOARD_PORT=8000
```

`DB_PATH` and `IMAGE_DIR` must be absolute, and identical for both services, or the bot writes one database while the site reads another.

## 4. Install the services

```bash
sudo cp deployment/quiz-grader-bot.service deployment/quiz-grader-dashboard.service \
  /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now quiz-grader-bot quiz-grader-dashboard
```

`enable --now` does both halves: start it today and bring it back at every boot. Doing only `start` is the classic mistake — everything works until the next reboot.

Both units run as `YOUR_USER`, not root, so the database and images stay owned by you.

## 5. Prove the shared database

```bash
systemctl is-active quiz-grader-bot quiz-grader-dashboard
.venv/bin/python -c "import sqlite3; print(sqlite3.connect('qsrsu.db').execute('select count(*) from questions').fetchone()[0])"
```

The first line must print `active` twice. The second prints the row count — above zero means the bot created the schema, which the dashboard deliberately never does.

## 6. Publish it with Tailscale Funnel

```bash
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up
sudo tailscale funnel --bg 8000
sudo tailscale funnel status
```

`tailscale up` prints a login link — open it once in a browser. `funnel --bg 8000` publishes `localhost:8000` at an HTTPS URL like `https://<server>.<tailnet>.ts.net`, and the certificate is Tailscale's problem, not yours.

Funnel is **outbound only**, so it needs no port forwarding, no public IP, and no permission from the ISP's router.

To make it private instead of public, replace funnel with:

```bash
sudo tailscale funnel --bg off
sudo tailscale serve --bg 8000
```

`serve` answers only devices signed into your own tailnet; `funnel` answers the whole internet.

## 7. Verify, in this order

```bash
systemctl is-active quiz-grader-bot quiz-grader-dashboard tailscaled
systemctl is-enabled quiz-grader-bot quiz-grader-dashboard
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8000
```

Expect `active` ×3, `enabled` ×2, and `200`. Local `200` with a dead public URL means the tunnel is the problem, not the app.

Then, from a phone with **Wi-Fi off** (mobile data on):

1. open the `*.ts.net` URL — archive loads;
2. send a photo to the bot — an answer arrives;
3. reload the site — the new question is there.

Step 3 is the real end-to-end test: it proves bot, database and dashboard are one system.

## 8. Day-two operations

```bash
sudo journalctl -u quiz-grader-bot -f
sudo journalctl -u quiz-grader-dashboard -f
sudo systemctl restart quiz-grader-bot quiz-grader-dashboard
```

Logs stream live with `-f` (`Ctrl+C` to stop). Restart only what you changed — the bot drops in-flight photos while it restarts.

```bash
sqlite3 ~/quiz-grader/qsrsu.db ".backup '/home/YOUR_USER/qsrsu-backup-$(date +%F).db'"
```

`.backup` takes a consistent snapshot while the bot is writing; a plain `cp` can catch the file mid-transaction.

Redeploy after a code change: rerun step 1, then restart both services. Dependencies only change when `requirements.txt` changes — then rerun the `pip install` line too.

## 9. Updating after a code change

```bash
bash deployment/push.sh
```

`push.sh` sends the repo minus `.env`, `qsrsu.db`, `images/` and venvs, then restarts both services and prints `active` twice. That is the whole update for a normal edit.

If `requirements.txt` changed, install the new packages on the server **before** the restart:

```bash
cd ~/quiz-grader && .venv/bin/pip install -r requirements.txt
```

Skip this when only Python, HTML or CSS changed — pip on every deploy is slow and can pull a newer transitive package than the one you tested.

If the *schema* changed (a new column or table):

```bash
sqlite3 ~/quiz-grader/qsrsu.db ".backup '/home/YOUR_USER/qsrsu-pre-update.db'"
```

`init_db()` only creates missing tables; it never alters existing ones. A new column needs a hand-written `ALTER TABLE`, and the backup turns a mistake into a five-minute restore.

## Optional: keep DuckDNS current

Only useful if you later move back to a forwarded port. The live site does not depend on it.

```bash
cp deployment/duckdns-update.example.sh ~/quiz-grader/deployment/duckdns-update.sh
nano ~/quiz-grader/deployment/duckdns-update.sh
chmod 700 ~/quiz-grader/deployment/duckdns-update.sh
crontab -e
```

Fill in the token, then add one short line to the crontab — the file is `.example` so a redeploy can never overwrite the real one:

```cron
*/5 * * * * /home/YOUR_USER/quiz-grader/deployment/duckdns-update.sh
```

Verify with `sudo journalctl -t duckdns -n 5 --no-pager`; `exit=0` is curl reporting success, and `getent hosts YOUR_SUBDOMAIN.duckdns.org` proves the record itself.

## Why not Caddy on ports 80/443

`deployment/Caddyfile` is kept for a network you control, but it is **not** used here.

The plan was DuckDNS + Caddy + Let's Encrypt, and it failed for two reasons: the ISP's `H3600P` ONT hides NAT/port-forwarding from the `user` account (the superuser password is not published), and inbound IPv6 was firewalled as well. With no inbound port, the ACME challenge can never be validated by Let's Encrypt — no amount of Caddy configuration can fix that, because the certificate is proof that traffic reaches the machine from outside.

Tailscale sidesteps the whole class of problem: the server dials out, so the router never has to accept a connection.

## Secrets rule

- `.env` exists only on the server, created by hand, mode `600`.
- `deployment/.env.example` holds placeholders only.
- The DuckDNS token is the password for that DNS record — keep it out of screenshots, chat and git.
- `exclude.txt` protects `.env`, `*.db`, `images/` from ever being copied over live data.
