# Running the Travel Hacking Toolkit in Claude Code Web (cloud only)

This guide covers using the toolkit entirely from claude.ai/code. You don't need a local terminal, the desktop app, Docker or your own infrastructure.
Verified by live test on **2026-12-01** (sample searches for 2027-01-20).

## 1. Cloud environment (one-time)

Cloud sessions run behind a network allowlist. On the stock **Default** environment, every travel host is blocked; only npm and PyPI get through. A dedicated personal environment named **`travel-hacking-toolkit`** has been created. Pick it in the environment menu whenever you start a travel session.

Settings → Claude Code → Environments → `travel-hacking-toolkit`:

| Setting | Value |
|---|---|
| Network access | Limited |
| Allow package managers | On (npm/npx for Airbnb MCP, Deutsche Bahn, Atlas Obscura) |
| Allow MCP server hosts | On |
| Allowed hosts (already set) | `mcp.skiplagged.com` `mcp.kiwi.com` `mcp.trivago.com` `mcp.ferryhopper.com` `seats.aero` `www.airbnb.com` `photon.komoot.io` `nominatim.openstreetmap.org` `en.wikipedia.org` `api.entur.io` `api.biltrewards.com` `www.atlasobscura.com` `app.services-bahn.de` `www.wheretocredit.com` `www.google.com` `api.duffel.com` `ignav.com` `serpapi.com` |
| **Add manually** | `app.vendo.noncd.db.de` (the Deutsche Bahn client now calls this host; the live test was blocked without it) |
| Optional, only with a key | `mcp.liteapi.travel`, `api.content.tripadvisor.com`, `booking-live-api.p.rapidapi.com`, `api.resrobot.se`, `www.rejseplanen.dk` |
| Repository | `borski/travel-hacking-toolkit` (or your fork) |
| Setup script | contents of [`scripts/cloud-setup.sh`](../scripts/cloud-setup.sh) (paste it in; it takes about 7 seconds and installs the skill npm deps, the Airbnb MCP and `jq`) |

### API keys (optional, free tiers only)
Don't paste keys into chat or into environment variables. They're stored in plain text there. Add them as **network secrets** on the environment instead. In the environment settings, add the key for its host and the proxy injects it into requests. Free-tier options worth adding:

| Key | Host | Free tier | Header |
|---|---|---|---|
| Duffel | `api.duffel.com` | search is free | `Authorization: Bearer` |
| Ignav | `ignav.com` | 1,000 requests | `X-Api-Key` |
| SerpAPI | `serpapi.com` | 100 searches/mo | query param `api_key` (proxy injection may not cover query params; test after adding) |
| Entur | `api.entur.io` | free, no key; `ET-Client-Name` header is set by the skill | — |

Not set up, on purpose: Seats.aero Pro, AwardWallet Business, and LiteAPI (all paid), plus every login-based skill (Chase, Amex, AA, Southwest monitor, TicketsAtWork). Those need financial or account credentials.

## 2. What works in the cloud (live test results)

The project `.mcp.json` **loads natively** in a cloud session on this environment: `mcp__skiplagged__*`, `mcp__kiwi__*`, `mcp__trivago__*`, `mcp__ferryhopper__*`, `mcp__seats-aero__*` and `mcp__airbnb__*` all connected. LiteAPI is refused, which is expected because its host isn't allowed and no key is set.

| Integration | Status | Evidence (SFO→NRT 2027-01-20 / Lisbon 01-20→23) |
|---|---|---|
| Skiplagged MCP | ✅ LIVE | 300 fares; ZIPAIR ZG25 nonstop $355; hidden-city UA837/NH7 $384 |
| Kiwi.com MCP | ✅ LIVE | 15 itineraries; ZG25 $366, ANA NH7 $456, KE via ICN $511 |
| Trivago MCP | ✅ LIVE | ~15 Lisbon hotels with multi-site deals ($61–$103/nt) |
| Ferryhopper MCP | ✅ LIVE | Piraeus→Santorini: 3 sailings, €48–€59 |
| Airbnb MCP (npx) | ✅ LIVE (scrape) | 18 listings/page, $228–$653 for 3 nights |
| Seats.aero MCP (keyless) | 🟡 CACHED | 18 award options (JAL 18.9k + $414, AA 35k + $5.60); data 3.5–25 h old. Verify before transferring points |
| Bilt portal flights | ✅ LIVE | public API, ~18 priced offers (Duffel-backed) |
| Atlas Obscura | ✅ LIVE | Lisbon places returned |
| Google Flights (headless Chromium) | ✅ LIVE | page rendered prices, no consent wall or captcha. `agent-browser` isn't installed; use Playwright, which is preinstalled |
| Entur (Norway) | ⚠️ reachable | HTTP 200 but 0 trips with the old test query; the test now sends coordinates and a date |
| Deutsche Bahn | ⛔ BLOCKED | needs `app.vendo.noncd.db.de` on the allowlist (see above) |
| Bilt hotels | ❌ UNAVAILABLE | hotel autocomplete now returns 401 `AUTHENTICATION_REQUIRED`, so the skill doc is out of date |
| Wikipedia airports | ❌ rate-limited | HTTP 429 to a generic User-Agent. Send a descriptive UA (the test script now does) |
| wheretocredit.com | ❌ bot wall | HTTP 403 from datacenter IPs |
| Duffel / Ignav / SerpAPI / RapidAPI / TripAdvisor / ResRobot / Rejseplanen | 🔑 NEEDS_KEY | not attempted |
| Southwest, AA, Chase, Amex, TicketsAtWork, VRBO, Sutochno | 🚫 NOT_CLOUD | Docker + login/bot-walled scraping; Docker images aren't practical in cloud sessions, and logins are out of scope |
| Local-data skills (transfer-partners, points-valuations, sweet-spots, premium-hotels, alliances, stopovers…) | ✅ | read `data/*.json`, no network |

Legend: LIVE = real-time provider response; CACHED = the provider serves cached data by design; BLOCKED = refused by the cloud proxy; UNAVAILABLE = reachable but refused or errored by the site.

## 3. Re-testing in any future session

```bash
python3 scripts/cloud-live-test.py --json /tmp/live-results.json
```
It sends one real, read-only search per integration and prints a status line for each. It never logs in or books, and key-gated services are skipped when their key isn't set.

## 4. Practical guidance for cloud sessions
- Free core stack: **Skiplagged + Kiwi** (cash flights), **Seats.aero MCP** (awards within 60 days, cached), **Trivago + Airbnb** (stays), **Ferryhopper**, **Google Flights via Playwright** (covers Southwest cash fares), plus the local-data skills for transfer and cpp math.
- The `CLAUDE.md` advice to "open a new terminal / `source ~/.zshrc`" doesn't apply here. In the cloud, keys come from environment network secrets.
- Session containers are temporary. Anything you want to keep, such as trip logs, has to be committed to a repo you can push to. Fork `borski/travel-hacking-toolkit` to get one.
