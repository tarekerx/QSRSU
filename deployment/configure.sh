#!/usr/bin/env bash
# Fill deployment placeholders with your real server values. Run once.
set -euo pipefail

cd "$(dirname "$0")/.."

ask() {
  local reply
  read -r -p "$1 [$2]: " reply
  printf '%s' "${reply:-$2}"
}

USER_NAME=$(ask "Linux user on the server" "YOUR_USER")
SERVER_ADDR=$(ask "Server IP or hostname" "YOUR_SERVER_IP")
SUBDOMAIN=$(ask "DuckDNS subdomain (Enter to keep placeholder)" "YOUR_SUBDOMAIN")

if [ "$USER_NAME" = "YOUR_USER" ] || [ "$SERVER_ADDR" = "YOUR_SERVER_IP" ]; then
  echo "username and server address are required." >&2
  exit 1
fi

exprs=(
  -e "s|YOUR_USER|$USER_NAME|g"
  -e "s|YOUR_SERVER_IP|$SERVER_ADDR|g"
)
if [ "$SUBDOMAIN" != "YOUR_SUBDOMAIN" ]; then
  exprs+=(-e "s|YOUR_SUBDOMAIN|$SUBDOMAIN|g")
fi

for f in deployment/Caddyfile deployment/push.sh \
         deployment/quiz-grader-bot.service deployment/quiz-grader-dashboard.service; do
  if grep -qE "YOUR_USER|YOUR_SERVER_IP|YOUR_SUBDOMAIN" "$f"; then
    sed -i "${exprs[@]}" "$f"
    echo "filled  $f"
  else
    echo "skipped $f (already configured)"
  fi
done

printf '\nuser=%s  server=%s  duckdns=%s\n' "$USER_NAME" "$SERVER_ADDR" "$SUBDOMAIN"
printf 'These files are now personal: git restore deployment/ puts placeholders back.\n'

# 1. Press Enter to accept the [default]; user and server must be real values.
# 2. Only files that still contain placeholders are touched, so re-runs are safe.
# 3. DEPLOY.md and .env.example are never edited: the repo keeps placeholders.
