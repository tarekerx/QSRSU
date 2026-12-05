#!/bin/sh
# Publishes this server's public IPv4 to DuckDNS; kept for a future network
# where ports 80/443 can actually be forwarded. Not needed by Tailscale.
TOKEN=REPLACE_WITH_REAL_DUCKDNS_TOKEN
/usr/bin/curl -s "https://www.duckdns.org/update?domains=YOUR_SUBDOMAIN&token=$TOKEN&ip=" >/dev/null
logger -t duckdns "update sent, exit=$?"

# 1. Copy to duckdns-update.sh on the server, fill the token, chmod 700.
# 2. DuckDNS names are lowercase-only, so the subdomain must match the record.
# 3. The .example name means a redeploy can never overwrite the real token file.
