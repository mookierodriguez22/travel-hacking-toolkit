#!/bin/bash
# Travel Hacking Toolkit: install keyless skill dependencies for cloud sessions
for r in travel-hacking-toolkit borski/travel-hacking-toolkit; do
  S="$r/plugins/travel-hacking-toolkit/skills"
  [ -d "$S" ] || continue
  for k in deutsche-bahn atlas-obscura; do
    (cd "$S/$k" && npm ci --no-audit --no-fund --silent) || echo "warn: npm ci failed for $k"
  done
done
npm install -g --no-audit --no-fund --silent @openbnb/mcp-server-airbnb@latest || echo "warn: airbnb MCP prefetch failed"
command -v jq >/dev/null || apt-get install -y -qq jq || true
exit 0
