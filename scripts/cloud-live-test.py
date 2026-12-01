#!/usr/bin/env python3
"""Live integration test for the Travel Hacking Toolkit in Claude Code Web (cloud).

Sends one REAL search to each free / keyless integration and classifies the result:

  LIVE         real-time request answered by the provider with real data
  CACHED       provider answered, but data is served from a cache by design
               (e.g. Seats.aero keyless MCP = cached award availability)
  BLOCKED      the cloud environment's network proxy refused the host
  NEEDS_KEY    integration requires an API key that is not set (not attempted)
  UNAVAILABLE  host reachable but service errored / rejected the request / bot-walled
  NOT_CLOUD    needs Docker+login, a logged-in browser, or financial credentials

No purchases, no logins, no bookings. Read-only search calls only.

Usage:  python3 scripts/cloud-live-test.py [--json out.json]
Requires: python3 stdlib, node/npx (for Airbnb MCP, Deutsche Bahn, Atlas Obscura).
"""
import json, os, subprocess, sys, time, urllib.request, urllib.error, datetime, pathlib, shutil

REPO = pathlib.Path(__file__).resolve().parent.parent
TODAY = datetime.date.today()
DEP = TODAY + datetime.timedelta(days=50)   # inside Seats.aero 60-day cached window
RET = DEP + datetime.timedelta(days=7)
CIN, COUT = DEP, DEP + datetime.timedelta(days=3)
UA = "travel-hacking-toolkit-cloud-test/1.0 (+https://github.com/borski/travel-hacking-toolkit)"
results = []


def rec(name, kind, status, detail):
    results.append({"integration": name, "kind": kind, "status": status, "detail": detail[:400]})
    print(f"[{status:<11}] {name:<28} {detail[:200]}", flush=True)


def http(url, method="GET", body=None, headers=None, timeout=45):
    h = {"User-Agent": UA, "Accept": "application/json"}
    h.update(headers or {})
    data = json.dumps(body).encode() if isinstance(body, (dict, list)) else body
    if data is not None and "Content-Type" not in h:
        h["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, dict(r.headers), r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers or {}), e.read().decode("utf-8", "replace")


def blocked(exc_or_status, text=""):
    s = str(exc_or_status) + text
    return ("Tunnel connection failed: 403" in s or "no rule or network setting allows" in s
            or "ProxyError" in s)


# ---------------------------------------------------------------- MCP (streamable HTTP)
class MCP:
    def __init__(self, url, headers=None):
        self.url, self.sid, self.n, self.extra = url, None, 0, headers or {}

    def rpc(self, method, params=None, notify=False):
        h = {"Accept": "application/json, text/event-stream", **self.extra}
        if self.sid:
            h["Mcp-Session-Id"] = self.sid
        msg = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        if not notify:
            self.n += 1
            msg["id"] = self.n
        st, hd, txt = http(self.url, "POST", msg, h, timeout=90)
        self.sid = {k.lower(): v for k, v in hd.items()}.get("mcp-session-id", self.sid)
        if notify:
            return None
        if st >= 400:
            raise RuntimeError(f"HTTP {st}: {txt[:300]}")
        if txt.lstrip().startswith("{"):
            return json.loads(txt)
        for line in txt.splitlines():          # SSE: take last data: JSON with our id
            if line.startswith("data:"):
                try:
                    j = json.loads(line[5:].strip())
                    if j.get("id") == self.n:
                        return j
                except ValueError:
                    pass
        raise RuntimeError(f"unparseable response: {txt[:300]}")

    def open(self):
        r = self.rpc("initialize", {"protocolVersion": "2025-03-26", "capabilities": {},
                                    "clientInfo": {"name": "thk-cloud-test", "version": "1"}})
        if "error" in r:
            raise RuntimeError(r["error"])
        self.rpc("notifications/initialized", notify=True)
        return self.rpc("tools/list", {}).get("result", {}).get("tools", [])

    def call(self, tool, args):
        return self.rpc("tools/call", {"name": tool, "arguments": args})


def text_of(resp):
    if "error" in resp:
        return "ERROR " + json.dumps(resp["error"])
    res = resp.get("result", {})
    parts = [c.get("text", "") for c in res.get("content", []) if c.get("type") == "text"]
    out = "\n".join(parts) or json.dumps(res.get("structuredContent", res))
    return ("TOOL_ERROR " if res.get("isError") else "") + out


def mcp_test(name, url, pick, kind="MCP (remote)", cached=False, headers=None):
    try:
        m = MCP(url, headers)
        tools = m.open()
        names = [t["name"] for t in tools]
        sel = pick(tools)
        if not sel:
            rec(name, kind, "UNAVAILABLE", f"connected, {len(names)} tools, no search tool matched: {names}")
            return
        tool, args = sel
        t0 = time.time()
        out = text_of(m.call(tool, args))
        dt = time.time() - t0
        bad = (out.startswith(("ERROR", "TOOL_ERROR")) or len(out) < 40
               or "validation error" in out[:300].lower())
        status = "UNAVAILABLE" if bad else ("CACHED" if cached else "LIVE")
        rec(name, kind, status, f"tools={len(names)} call={tool}({json.dumps(args)}) {dt:.1f}s -> "
            + out.replace("\n", " ")[:260])
    except Exception as e:  # noqa
        rec(name, kind, "BLOCKED" if blocked(e) else "UNAVAILABLE", f"{type(e).__name__}: {e}")


def fill(schema, overrides):
    """Build args for a tool from its JSON schema using keyword heuristics."""
    props = (schema or {}).get("properties", {})
    req = (schema or {}).get("required", list(props))
    guess = {
        "origin": "SFO", "from": "SFO", "departure_airport": "SFO", "fly_from": "SFO", "source": "SFO",
        "destination": "NRT", "to": "NRT", "arrival_airport": "NRT", "fly_to": "NRT",
        "depart": DEP.isoformat(), "departure_date": DEP.isoformat(), "date": DEP.isoformat(),
        "outbound": DEP.isoformat(), "start": DEP.isoformat(),
        "return": RET.isoformat(), "return_date": RET.isoformat(),
        "check_in": CIN.isoformat(), "checkin": CIN.isoformat(), "arrival": CIN.isoformat(),
        "check_out": COUT.isoformat(), "checkout": COUT.isoformat(),
        "location": "Lisbon", "city": "Lisbon", "query": "Lisbon", "destination_city": "Lisbon",
        "adults": 2, "passengers": 1, "guests": 2,
    }
    args = {}
    for k in req:
        p = props.get(k, {})
        kl = k.lower().replace("-", "_")
        val = overrides.get(k)
        if val is None:
            val = next((v for g, v in sorted(guess.items(), key=lambda x: -len(x[0])) if g in kl), None)
        if val is None and "enum" in p:
            val = p["enum"][0]
        ptype = p.get("type")
        if isinstance(ptype, list):  # e.g. ["string", "null"] -> first non-null type
            ptype = next((t for t in ptype if t != "null"), None)
        if val is None:
            val = {"integer": 1, "number": 1, "boolean": False, "array": []}.get(ptype, "")
        if ptype in ("integer", "number") and isinstance(val, str):
            continue
        if "date" in kl and isinstance(val, str) and "format" in json.dumps(p) and "dd/mm" in json.dumps(p).lower():
            val = datetime.date.fromisoformat(val).strftime("%d/%m/%Y")
        args[k] = val
    return args


def picker(keywords, overrides=None, avoid=("book", "purchase", "reserve", "checkout", "pay")):
    def pick(tools):
        for kw in keywords:
            for t in tools:
                n = t["name"].lower()
                if kw in n and not any(a in n for a in avoid):
                    return t["name"], fill(t.get("inputSchema"), overrides or {})
        return None
    return pick


# ---------------------------------------------------------------- tests
def test_remote_mcps():
    mcp_test("Skiplagged MCP (flights)", "https://mcp.skiplagged.com/mcp", picker(["flight", "search"]))
    mcp_test("Kiwi.com MCP (flights)", "https://mcp.kiwi.com", picker(["search-flight", "flight", "search"],
             {"flyFrom": "SFO", "flyTo": "NRT",
              "departureDate": DEP.strftime("%d/%m/%Y")}))
    mcp_test("Trivago MCP (hotels)", "https://mcp.trivago.com/mcp",
             picker(["accommodation-search", "search", "hotel"], {"departure": COUT.isoformat()}))
    mcp_test("Ferryhopper MCP (ferries)", "https://mcp.ferryhopper.com/mcp",
             picker(["search_ferry_trips", "trip", "route", "search"],
                    {"departureLocation": "Piraeus", "arrivalLocation": "Santorini", "date": DEP.isoformat()}))
    mcp_test("Seats.aero MCP (awards, keyless)", "https://seats.aero/mcp",
             picker(["get_flights", "search", "availability", "award"],
                    {"origins": ["SFO"], "destinations": ["NRT"], "start_date": DEP.isoformat(),
                     "end_date": DEP.isoformat()}), cached=True)
    if os.environ.get("LITEAPI_API_KEY"):
        mcp_test("LiteAPI MCP (hotels)", "https://mcp.liteapi.travel/api/mcp", picker(["search", "hotel"]),
                 headers={"Authorization": "Bearer " + os.environ["LITEAPI_API_KEY"]})
    else:
        rec("LiteAPI MCP (hotels)", "MCP (remote)", "NEEDS_KEY", "LITEAPI_API_KEY not set")


def test_airbnb():
    name, kind = "Airbnb MCP (stdio via npx)", "MCP (npx)"
    if not shutil.which("npx"):
        return rec(name, kind, "UNAVAILABLE", "npx not installed")
    msgs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26",
         "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "airbnb_search", "arguments": {
            "location": "Lisbon, Portugal", "checkin": CIN.isoformat(), "checkout": COUT.isoformat(), "adults": 2}}},
    ]
    try:
        p = subprocess.Popen(["npx", "-y", "@openbnb/mcp-server-airbnb@latest", "--ignore-robots-txt"],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        for m in msgs[:2]:
            p.stdin.write(json.dumps(m) + "\n"); p.stdin.flush()
        time.sleep(3)
        p.stdin.write(json.dumps(msgs[2]) + "\n"); p.stdin.flush()
        out, deadline = "", time.time() + 120
        while time.time() < deadline:
            line = p.stdout.readline()
            if not line:
                break
            if '"id":2' in line.replace(" ", ""):
                out = line; break
        p.kill()
        txt = text_of(json.loads(out)) if out else "no response"
        ok = ("searchResults" in txt or "listing" in txt.lower()) and not txt.startswith(("ERROR", "TOOL_ERROR"))
        rec(name, kind, "LIVE" if ok else ("BLOCKED" if blocked(txt) else "UNAVAILABLE"),
            txt.replace("\n", " ")[:260])
    except Exception as e:
        rec(name, kind, "UNAVAILABLE", f"{type(e).__name__}: {e}")


def rest(name, fn, kind="REST (keyless)"):
    try:
        status, detail = fn()
        rec(name, kind, status, detail)
    except Exception as e:
        rec(name, kind, "BLOCKED" if blocked(e) else "UNAVAILABLE", f"{type(e).__name__}: {e}")


def bilt_hotels():
    st, _, t = http("https://api.biltrewards.com/public/travel/hotels/auto-complete?query=Lisbon")
    if st != 200:
        return "UNAVAILABLE", f"autocomplete HTTP {st}: {t[:200]}"
    return "LIVE", "hotel autocomplete -> " + t[:240]


def bilt_flights():
    import urllib.parse
    q = urllib.parse.urlencode({"departureDate": DEP.isoformat(), "origin": "SFO", "destination": "NRT",
                                "adults": 1, "cabinClass": "economy"})
    st, _, t = http("https://api.biltrewards.com/public/travel/flights/search?" + q)
    if st not in (200, 201) or '"id"' not in t:
        return "UNAVAILABLE", f"flight search HTTP {st}: {t[:200]}"
    sid = json.loads(t)["data"]["id"]
    for _ in range(10):
        time.sleep(3)
        st, _, t = http(f"https://api.biltrewards.com/public/travel/flights/search/{sid}")
        if '"remainingBatches":0' in t.replace(" ", ""):
            break
    n = t.count('"totalAmount"') or t.count('"total_amount"') or t.count('"points"')
    return ("LIVE" if st == 200 and n else "UNAVAILABLE"), f"search {sid} poll HTTP {st}, ~{n} priced offers, {len(t)} bytes"


def wikipedia():
    st, _, t = http("https://en.wikipedia.org/w/api.php?action=parse&page=Lisbon_Airport&prop=wikitext"
                    "&formatversion=2&format=json")
    ok = st == 200 and "Airlines and destinations" in t
    return ("LIVE" if ok else "UNAVAILABLE"), f"HTTP {st}, {len(t)} bytes, airlines table={'yes' if ok else 'no'}"


def entur():
    name = os.environ.get("ENTUR_CLIENT_NAME") or "thk-cloud-test"
    q = {"query": ('{ trip(from:{coordinates:{latitude:59.9111 longitude:10.7528}} '
                   'to:{coordinates:{latitude:60.3904 longitude:5.3330}} '
                   'dateTime:"%sT08:00:00+01:00" numTripPatterns:2)'
                   '{ tripPatterns { startTime duration legs { mode line { publicCode } } } } }') % DEP.isoformat()}
    st, _, t = http("https://api.entur.io/journey-planner/v3/graphql", "POST", q, {"ET-Client-Name": name})
    ok = st == 200 and '"startTime"' in t and '"errors"' not in t
    return ("LIVE" if ok else "UNAVAILABLE"), f"Oslo S -> Bergen HTTP {st}: {t[:220]}"


def wheretocredit():
    st, _, t = http("https://www.wheretocredit.com/en/AY/Z", headers={"Accept": "text/html"})
    ok = st == 200 and ("Finnair" in t or "earning" in t.lower())
    return ("LIVE" if ok else "UNAVAILABLE"), f"HTTP {st}, {len(t)} bytes"


def node_skill(name, skill, cmd):
    d = REPO / "plugins/travel-hacking-toolkit/skills" / skill
    def fn():
        if not (d / "node_modules").exists():
            subprocess.run(["npm", "install", "--silent", "--no-audit", "--no-fund"], cwd=d, check=True,
                           capture_output=True, timeout=300)
        r = subprocess.run(cmd, cwd=d, capture_output=True, text=True, timeout=120)
        out = (r.stdout + r.stderr).strip()
        if r.returncode == 0 and len(r.stdout) > 40:
            return "LIVE", out.replace("\n", " | ")[:260]
        return ("BLOCKED" if blocked(out) else "UNAVAILABLE"), f"rc={r.returncode} " + out[:260]
    rest(name, fn, "Node script (keyless)")


def keyed(name, env, fn):
    if not all(os.environ.get(e) for e in env):
        return rec(name, "REST (API key)", "NEEDS_KEY", f"{' + '.join(env)} not set — not attempted")
    rest(name, fn, "REST (API key)")


def duffel():
    body = {"data": {"slices": [{"origin": "SFO", "destination": "NRT", "departure_date": DEP.isoformat()}],
                     "passengers": [{"type": "adult"}], "cabin_class": "economy"}}
    st, _, t = http("https://api.duffel.com/air/offer_requests?return_offers=true&supplier_timeout=20000", "POST",
                    body, {"Authorization": "Bearer " + os.environ["DUFFEL_API_KEY_LIVE"], "Duffel-Version": "v2"},
                    timeout=60)
    n = t.count('"total_amount"')
    return ("LIVE" if st in (200, 201) and n else "UNAVAILABLE"), f"HTTP {st}, {n} offers"


def ignav():
    st, _, t = http("https://ignav.com/api/fares/one-way", "POST",
                    {"origin": "SFO", "destination": "NRT", "departure_date": DEP.isoformat()},
                    {"X-Api-Key": os.environ["IGNAV_API_KEY"]})
    return ("LIVE" if st == 200 else "UNAVAILABLE"), f"HTTP {st}: {t[:200]}"


def serpapi():
    st, _, t = http("https://serpapi.com/search.json?engine=google_hotels&q=Lisbon&check_in_date="
                    f"{CIN}&check_out_date={COUT}&adults=2&currency=USD&api_key={os.environ['SERPAPI_API_KEY']}")
    return ("LIVE" if st == 200 and "properties" in t else "UNAVAILABLE"), f"HTTP {st}, {len(t)} bytes"


NOT_CLOUD = [
    ("Southwest (Docker/Patchright)", "Needs Docker daemon + residential-looking browser; airline login for monitor"),
    ("American Airlines balance", "Needs aa.com login credentials (not requested)"),
    ("Chase Travel portal", "Needs chase.com banking login — financial credentials, out of scope"),
    ("Amex Travel portal", "Needs americanexpress.com login — financial credentials, out of scope"),
    ("TicketsAtWork", "Needs employer perks login"),
    ("AwardWallet", "Needs paid Business account API key + user ID"),
    ("Seats.aero Partner API / live search", "Needs Seats.aero Pro subscription (not purchased)"),
    ("VRBO / Sutochno (Docker)", "Docker + browser scraping; bot-walled from datacenter IPs"),
]


def main():
    print(f"Travel Hacking Toolkit cloud live test — {datetime.datetime.now().isoformat(timespec='seconds')}")
    print(f"Sample dates: depart {DEP}, return {RET}; hotel {CIN}..{COUT}\n")
    test_remote_mcps()
    test_airbnb()
    rest("Bilt portal hotels", bilt_hotels)
    rest("Bilt portal flights", bilt_flights)
    rest("Wikipedia airports", wikipedia)
    rest("Entur (Norway transit)", entur)
    rest("wheretocredit.com", wheretocredit)
    node_skill("Deutsche Bahn (db-vendo)", "deutsche-bahn",
               ["node", "scripts/search_trains.mjs", "journeys", "Frankfurt(Main)Hbf", "Berlin Hbf",
                "--date", DEP.isoformat(), "--time", "09:00", "--results", "3"])
    node_skill("Atlas Obscura", "atlas-obscura", ["node", "ao.mjs", "quick", "38.7223", "-9.1393"])
    keyed("Duffel (cash fares)", ["DUFFEL_API_KEY_LIVE"], duffel)
    keyed("Ignav (cash fares)", ["IGNAV_API_KEY"], ignav)
    keyed("SerpAPI Google Hotels", ["SERPAPI_API_KEY"], serpapi)
    for k in ("RAPIDAPI_KEY", "TRIPADVISOR_API_KEY", "RESROBOT_API_KEY", "REJSEPLANEN_API_KEY"):
        if not os.environ.get(k):
            rec(k.replace("_API_KEY", "").replace("_KEY", "").title(), "REST (API key)", "NEEDS_KEY",
                f"{k} not set — not attempted")
    for n, why in NOT_CLOUD:
        rec(n, "Docker / login", "NOT_CLOUD", why)
    counts = {}
    for r in results:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    print("\nSummary:", ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    if "--json" in sys.argv:
        out = sys.argv[sys.argv.index("--json") + 1]
        pathlib.Path(out).write_text(json.dumps({"run_at": datetime.datetime.now().isoformat(),
                                                 "results": results}, indent=2))
        print("wrote", out)


if __name__ == "__main__":
    main()
