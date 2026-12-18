import os, json, re, math, time, urllib.request, urllib.error, unicodedata
from datetime import datetime, timezone, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
import xml.etree.ElementTree as ET

STATE = Path("marketplace/tradera-state.json")
KEYS = ["TRADERA_APP_ID", "TRADERA_APP_KEY", "DISCORD_WEBHOOK_TRADERA_VINTAGE", "DISCORD_WEBHOOK_TRADERA_AUCTIONS"]
AUCTION = {"Auction", "AuctionWithBuyItNow"}
# Reset only the new-listings time window at deployment, not notification IDs.
VINTAGE_TRACK_FROM = datetime(2026, 12, 18, 14, 14, tzinfo=timezone.utc)
VINTAGE_OVERLAP = timedelta(minutes=10)  # search-index delay tolerance
POKEMON = re.compile(r"\bpokemon(?:[- ]?(?:kort(?:en|et)?|kart(?:e|en)|cards?))?\b")
VINTAGE_SEARCHES = (("", 293307), ("pokemon", 0), ("pokemonkort", 0), ("pokemonkarte", 0))
VINTAGE = re.compile(r"\b(?:199[89]|200[0-9]|2010|gold[\s-]*star|shining|crystal|lv\.?\s*x|prime|vintage|dragon\s*frontiers|crystal\s*guardians|holon\s*phantoms|delta\s*species|legend\s*maker|unseen\s*forces|power\s*keepers|hidden\s*legends|fire\s*red\s*leaf\s*green|ruby\s*(?:and|&)\s*sapphire|silver\s*border|base\s*set|jungle|fossil|team\s*rocket|neo\s*(?:genesis|discovery|revelation|destiny)|ex\s*(?:ruby|sandstorm|dragon|hidden|fire|deoxys|emerald|unseen|delta|legend|power|crystal|holon))\b")
def normalize(s):
    return "".join(c for c in unicodedata.normalize("NFKD", s.lower()) if not unicodedata.combining(c))
def vintage(title):
    s = normalize(title)
    if re.search(r"\b(expedition|aquapolis|skyridge)\b", s):
        return bool(re.search(r"\bholo\b", s)) and not re.search(r"\bnon[ -]?holo\b|\breverse\b", s)
    return bool(VINTAGE.search(s))
def request(url, data=None, headers=None):
    h = {"User-Agent":"PokemonMarketplaceMonitor/1.0", **(headers or {})}
    if data is not None:
        h["Content-Type"]="application/json"
    req=urllib.request.Request(url, data=None if data is None else json.dumps(data).encode(), headers=h)
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as res:
                raw=res.read()
                return raw
        except urllib.error.HTTPError as e:
            if e.code not in (429,500,502,503,504) or attempt==2:
                raise RuntimeError(f"HTTP {e.code}") from None
            time.sleep(2**attempt)
        except (OSError, TimeoutError):
            if attempt==2: raise RuntimeError("Network request failed") from None
            time.sleep(2**attempt)
def api(path, data=None):
    return json.loads(request("https://api.tradera.com/v4/"+path,data,{"X-App-Id":os.environ[KEYS[0]],"X-App-Key":os.environ[KEYS[1]]}))
def fx():
    root=ET.fromstring(request("https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"))
    return next(float(e.attrib["rate"]) for e in root.iter() if e.attrib.get("currency")=="SEK")
def end(item):
    return datetime.fromisoformat(item["endDate"].replace("Z","+00:00"))
def search(query, mode, rate, now, previously_scanned):
    params={"searchWords":query,"categoryId":0,"mode":"And","itemStatus":"Active","itemType":"All","orderBy":"StartDateDescending","itemsPerPage":240}
    if mode=="auctions":
        params.update(itemType="Auction",orderBy="EndDateAscending",priceMinimum=math.ceil(50*rate),bidsMinimum=1)
    for page in range(1,13):
        result=api("search/advanced",{**params,"pageNumber":page})
        if result.get("errors"): raise RuntimeError("Tradera search returned errors")
        items=result.get("items") or []
        # Search is sorted newest-first / ending-first. Stop when a full page was scanned
        # on an earlier run; bid and threshold checks still execute on that page.
        already_scanned = bool(items) and all(str(x["id"]) in previously_scanned for x in items)
        for item in items:
            if mode=="auctions" and end(item)>now+timedelta(hours=12): return
            yield item
        if already_scanned and mode=="vintage": return
        if not items or page>=result["totalNumberOfPages"]: return
    print("WARNING: page cap reached", mode, query)
def listing_start(item, cache):
    """SearchItem has no startDate in v4; fetch the actual item when needed."""
    key = str(item["id"])
    if key not in cache:
        try:
            detail = item if item.get("startDate") else api(f"items/{int(key)}")
        except RuntimeError as exc:
            if str(exc) == "HTTP 404":  # removed between search and detail lookup
                cache[key] = None
                return None
            raise
        try:
            started = datetime.fromisoformat(detail["startDate"].replace("Z", "+00:00"))
        except (KeyError, ValueError, TypeError, AttributeError) as exc:
            raise RuntimeError(f"Tradera missing/invalid startDate for item {key}") from exc
        if started.tzinfo is None:
            started = started.replace(tzinfo=ZoneInfo("Europe/Stockholm"))
        cache[key] = started
    return cache[key]

def vintage_cutoff(state):
    last = state.get("vintage_last_success")
    return max(VINTAGE_TRACK_FROM, datetime.fromisoformat(last)-VINTAGE_OVERLAP) if last else VINTAGE_TRACK_FROM

def eligible(item, mode, rate, now, pokemon_category=False):
    title=normalize(item.get("shortDescription") or "")
    if item.get("isEnded") or end(item)<=now: return False
    if mode=="vintage":
        if not pokemon_category and not POKEMON.search(title): return False
    elif not re.search(r"\b(?:pokemon|pok[eé]monkort|pokemonkort)\b",title): return False
    if re.search(r"\b(?:proxy|fake|replika|digital|online code|booster box|playmat|figur|plush)\b",title): return False
    if mode=="vintage":
        if re.search(r"\b(?:game\s*boy|gba|nintendo|booster|bundle|tin|stalbox|special\s*box|elite\s*trainer|etb|binder|shining\s*fates|shining\s*legends|destined\s*rivals|journey\s*together)\b", title):
            return False
        return vintage(title)
    return (item.get("itemType") in AUCTION and (item.get("bidCount") or 0)>=1
            and (item.get("maxBid") or 0)>=50*rate and end(item)<=now+timedelta(hours=12))

def scan_vintage(state, rate, now, seller_cache):
    cutoff = vintage_cutoff(state)
    seen = state.setdefault("vintage", {})
    starts, checked = {}, set()
    pages = scanned = candidates = too_old = rejected = sent = 0
    print(f"vintage scan window {cutoff.isoformat()} -> {now.isoformat()}", flush=True)
    for query, category in VINTAGE_SEARCHES:
        params = dict(searchWords=query, categoryId=category, mode="And",
                      itemStatus="Active", itemType="All", orderBy="StartDateDescending",
                      itemsPerPage=240)
        page = 1
        visited = set()
        while True:
            result = api("search/advanced", {**params, "pageNumber":page})
            if result.get("errors"):
                raise RuntimeError(f"Tradera vintage search error: category={category} query={query!r}")
            items = result.get("items") or []
            if not items:
                break
            signature = tuple(str(item["id"]) for item in items)
            if signature in visited:
                raise RuntimeError("Tradera repeated a search page; vintage cursor not advanced")
            visited.add(signature)
            pages += 1
            scanned += len(items)
            for item in items:
                key = str(item["id"])
                if key in seen or key in checked:
                    continue
                if not eligible(item,"vintage",rate,now,pokemon_category=bool(category)):
                    continue
                checked.add(key)
                candidates += 1
                started = listing_start(item, starts)
                if started is None:
                    continue
                if not cutoff <= started <= now:
                    too_old += 1
                    continue
                allowed, feedback = seller_feedback(item,seller_cache)
                if not allowed:
                    rejected += 1
                    continue
                notify({**item,"startDate":started.isoformat()}, "vintage", rate, feedback)
                seen[key] = end(item).isoformat()
                save(state)  # retain Discord delivery IDs even if later requests fail
                sent += 1
            # The search is sorted by startDate descending. Verify the page boundary
            # with the detail endpoint rather than guessing from previously seen IDs.
            oldest = next((stamp for item in reversed(items)
                           if (stamp := listing_start(item, starts)) is not None), None)
            if oldest is not None and oldest < cutoff:
                break
            if page >= result["totalNumberOfPages"]:
                break
            page += 1
    # Advance only after every search and every Discord delivery succeeded.
    state["vintage_last_success"] = now.isoformat()
    state.pop("scanned_vintage", None)  # legacy full inventory cache no longer used
    save(state)
    print(f"vintage notified {sent}; pages={pages} results={scanned} candidates={candidates} outside_window={too_old} seller_rejected={rejected} detail_lookups={len(starts)}", flush=True)

def save(state):
    STATE.parent.mkdir(parents=True,exist_ok=True)
    tmp=STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state,sort_keys=True),encoding="utf-8")
    tmp.replace(STATE)
def feedback_decision(summary):
    period = summary.get("lastTwelveMonth") if isinstance(summary, dict) else None
    if not isinstance(period, dict):
        return True, "⚠️ Verkäuferbewertungen nicht verfügbar"
    p, n = period.get("totalPositive"), period.get("totalNegative")
    if type(p) is not int or type(n) is not int or min(p,n)<0:
        return True, "⚠️ Verkäuferbewertungen nicht verfügbar"
    total = p+n
    pct = 100*p/total if total else 0
    return total>=10 and 100*p>=90*total, f"{pct:.1f}% positiv · {total} Bewertungen (12 Monate)"

def seller_feedback(item, cache):
    seller = item.get("sellerId")
    if not seller:
        return feedback_decision(None)
    if seller not in cache:
        try:
            cache[seller] = feedback_decision(api(f"users/{int(seller)}/feedback/summary"))
        except (RuntimeError, ValueError, TypeError):
            cache[seller] = feedback_decision(None)
    return cache[seller]

def notify(item, mode, rate, feedback):
    auction = item.get("itemType") in AUCTION
    price = (item.get("maxBid") or item.get("openingBid") or item.get("nextBid")) if auction else item.get("buyItNowPrice")
    label = f"**{price/rate:,.2f} €**\n{price:,} SEK".replace(",", " ") if price is not None else "Unbekannt"
    stamp = int(end(item).timestamp())
    url = item.get("itemLink") or item.get("itemUrl") or f"https://www.tradera.com/item/{item['categoryId']}/{item['id']}"
    embed = {
        "author": {"name": "TRADERA  /  VINTAGE WATCH" if mode=="vintage" else "TRADERA  /  AUCTION WATCH"},
        "title": (item.get("shortDescription") or "Pokemon")[:256],
        "url": url,
        "color": 0xC69B55 if mode=="vintage" else 0x348C82,
        "fields": [
            {"name": "💰 Aktuelles Gebot" if auction else "💰 Sofortkauf", "value": label, "inline": True},
            {"name": "🔨 Gebote" if auction else "🏷️ Angebotsart", "value": str(item.get("bidCount", item.get("totalBids", "Unbekannt"))) if auction else "Festpreis", "inline": True},
            {"name": "⏳ Endet", "value": f"<t:{stamp}:R>\n<t:{stamp}:f>", "inline": False},
            {"name": "👤 Verkäufer", "value": feedback, "inline": False},
            {"name": "🔗 Angebot", "value": f"[Auf Tradera ansehen]({url})", "inline": False}
        ],
        "footer": {"text": "Pokémon Marketplace Monitor • EUR-Richtwert ohne Versand und Gebühren"}
    }
    if mode == "vintage" and item.get("startDate"):
        started = int(datetime.fromisoformat(item["startDate"]).timestamp())
        embed["fields"].insert(2, {"name":"🆕 Eingestellt", "value":f"<t:{started}:R>\n<t:{started}:f>", "inline":False})
    links = item.get("imageLinks") or []
    picture = next((x for x in links if isinstance(x,str) and x.startswith("https://")), None) if isinstance(links,list) else None
    if picture:
        embed["image"] = {"url": picture}
    elif (item.get("thumbnailLink") or "").startswith("https://"):
        embed["thumbnail"] = {"url": item["thumbnailLink"]}
    request(os.environ[KEYS[2 if mode=="vintage" else 3]], {"embeds":[embed],"allowed_mentions":{"parse":[]}})
    time.sleep(0.5)
def main():
    missing=[k for k in KEYS if not os.getenv(k)]
    if missing:
        raise SystemExit("Missing secrets: " + ", ".join(missing))
    rate=fx()
    now=datetime.now(timezone.utc)
    state=json.loads(STATE.read_text()) if STATE.exists() else {}
    seller_cache={}
    failures=[]
    for mode in ("auctions","vintage"):
        try:
            seen=state.setdefault(mode,{})
            for key, expiry in list(seen.items()):
                if datetime.fromisoformat(expiry)<now-timedelta(days=7):
                    del seen[key]
            if mode=="vintage":
                scan_vintage(state,rate,now,seller_cache)
                continue
            scanned=state.setdefault("scanned_"+mode,{})
            for item_id, updated in list(scanned.items()):
                if datetime.fromisoformat(updated)<now-timedelta(days=14):
                    del scanned[item_id]
            previously_scanned=set(scanned)
            found={}
            for query in ("pokemon","pokemonkort"):
                for item in search(query,mode,rate,now,previously_scanned):
                    scanned[str(item["id"])]=now.isoformat()
                    if eligible(item,mode,rate,now):
                        found[str(item["id"])]=item
            count=0
            for key,item in found.items():
                if key in seen: continue
                allowed, feedback = seller_feedback(item,seller_cache)
                if not allowed: continue
                notify(item,mode,rate,feedback)
                seen[key]=end(item).isoformat()
                save(state)
                count+=1
            save(state)
            print(mode, "notified", count)
        except Exception as exc:
            failures.append(mode)
            print(f"ERROR: {mode}: {type(exc).__name__}: {exc}", flush=True)
    if failures:
        raise SystemExit("Failed monitor scan(s): " + ", ".join(failures))
if __name__=="__main__":
    main()
