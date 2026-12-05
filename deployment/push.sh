#!/usr/bin/env bash
# Push local edits to the server and restart both services. Run from anywhere.
set -euo pipefail

SERVER=YOUR_USER@YOUR_SERVER_IP
REMOTE=quiz-grader   # relative to the server's home directory

cd "$(dirname "$0")/.."

tar --exclude-from=deployment/exclude.txt --warning=no-file-changed -czf - . \
  | ssh "$SERVER" "mkdir -p \"\$HOME/$REMOTE\" && tar -xzf - -C \"\$HOME/$REMOTE\""

ssh -t "$SERVER" "sudo systemctl restart quiz-grader-bot quiz-grader-dashboard \
  && systemctl is-active quiz-grader-bot quiz-grader-dashboard"

# 1. All paths are relative: this script works from any folder, any drive.
# 2. $HOME is expanded on the server, so the target is <home>/quiz-grader.
# 3. Two "active" lines mean both services restarted; anything else, read the logs.
