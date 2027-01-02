#!/usr/bin/env python3
"""eBay auction monitor. Python standard library only."""
import argparse
import base64
import datetime as dt
import json
import os
import re
from pathlib import Path
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from marketplace import tradera as rules

ROOT = Path(__file__).resolve().parent
UTC = dt.timezone.utc


def request_json(url, *, method='GET', headers=None, data=None):
    req = urllib.request.Request(url, method=method, headers=headers or {}, data=data)
    try:
        with urllib.request.urlopen(req, timeout=25) as response:
            body = response.read()
            return json.loads(body) if body else {}
    except urllib.error.HTTPError as exc:
        details = exc.read(1000).decode('utf-8', errors='replace')
        raise RuntimeError(f'HTTP {exc.code} from {urllib.parse.urlsplit(url).netloc}: {details}') from None


def token():
    client = os.environ['EBAY_CLIENT_ID']
    secret = os.environ['EBAY_CLIENT_SECRET']
    basic = base64.b64encode(f'{client}:{secret}'.encode()).decode()
    payload = urllib.parse.urlencode({'grant_type': 'client_credentials', 'scope': 'https://api.ebay.com/oauth/api_scope'}).encode()
    response = request_json('https://api.ebay.com/identity/v1/oauth2/token', method='POST', headers={
        'Authorization': f'Basic {basic}', 'Content-Type': 'application/x-www-form-urlencoded'}, data=payload)
    return response['access_token']


def utc_string(value):
    return value.astimezone(UTC).strftime('%Y-%m-%dT%H:%M:%S.000Z')


def parse_date(value):
    return dt.datetime.fromisoformat(value.replace('Z', '+00:00'))


def load_config():
    with (ROOT / 'config.json').open(encoding='utf-8') as f:
        config = json.load(f)
    assert isinstance(config['searches'], list) and config['searches'], 'searches must not be empty'
    assert int(config['min_bids']) >= 1
    assert 0 < float(config['ending_within_hours']) <= 168
    assert config["card_category_id"] and isinstance(config["allowed_countries"], list)
    return config


# Retain the old ID history, but do not replay weeks of historical stock when
# the newly scheduled monitor goes live. Subsequent scans catch up normally.
VINTAGE_TRACK_FROM = dt.datetime(2027, 1, 2, 9, 0, tzinfo=UTC)
VINTAGE_OVERLAP = dt.timedelta(minutes=10)
PAGE_SIZE = 200
API_LIMIT = 50  # documented Browse API maximum of 10,000 results per query


def query_plan(config):
    """Reuse Tradera's targeted search groups with eBay's OR query syntax.
    Group terms are locally validated; broad searches still require Pokémon context.
    """
    # A single broad OR query plus batched distinctive terms reduces the
    # minimum API volume at a 15-minute cadence. Local matching stays strict.
    yield "(" + ",".join(config["searches"]) + ")", None
    words = dict.fromkeys(word for group in rules.GROUP_SEARCH_TERMS for word in group.split())
    words.update(dict.fromkeys(("corocoro","poncho","pretend","ponchopikachu","xy-p","sm-p","play","lp","dpt-p")))
    batch = []
    for word in words:
        if batch and len("(" + ",".join(batch + [word]) + ")") > 95:
            yield "(" + ",".join(batch) + ")", "shared"
            batch = []
        batch.append(word)
    if batch:
        yield ("(" + ",".join(batch) + ")" if len(batch)>1 else batch[0]), "shared"


def valid_item(item, config, now, mode, target):
    if not item.get("itemId") or not item.get("itemWebUrl"):
        return False
    country = ((item.get("itemLocation") or {}).get("country") or "").upper()
    if country not in config["allowed_countries"]:
        return False
    title = item.get("title") or ""
    if target == "shared" and not rules.targeted_vintage(title):
        return False
    if not rules.eligible_title(title, mode):
        return False
    ending = item.get("itemEndDate")
    if ending and parse_date(ending) <= now:
        return False
    if mode == "vintage":
        return bool(set(item.get("buyingOptions", [])) & {"AUCTION","FIXED_PRICE","BEST_OFFER"})
    if "AUCTION" not in item.get("buyingOptions", []) or not ending:
        return False
    if not now < parse_date(ending) <= now + dt.timedelta(hours=float(config["ending_within_hours"])):
        return False
    if int(item.get("bidCount") or 0) < int(config["min_bids"]):
        return False
    # Match Tradera: actual current bid, not the Buy It Now / opening price.
    price = item.get("currentBidPrice") or {}
    if price.get("currency") != "EUR" or not price.get("value"):
        return False
    value = float(price["value"])
    return value >= float(config["min_price"]) and (config.get("max_price") is None or value <= float(config["max_price"]))


def scan(access_token, config, now, mode, since=None):
    if mode == "vintage":
        filters = "buyingOptions:{FIXED_PRICE|AUCTION}," + f"itemStartDate:[{utc_string(since)}..{utc_string(now)}]"
        sort = "newlyListed"
    else:
        horizon = now + dt.timedelta(hours=float(config["ending_within_hours"]))
        filters = ",".join(["buyingOptions:{AUCTION}", f"bidCount:[{int(config['min_bids'])}]",
                            f"itemEndDate:[{utc_string(now)}..{utc_string(horizon)}]"])
        sort = "endingSoonest"
    headers = {"Authorization": f"Bearer {access_token}", "X-EBAY-C-MARKETPLACE-ID": config["marketplace"], "Accept": "application/json"}
    unique = {}
    complete = True
    for query,target in dict.fromkeys(query_plan(config)):
        visited = set()
        for page in range(API_LIMIT):
            params = {"q":query, "filter":filters, "sort":sort, "limit":str(PAGE_SIZE), "offset":str(page*PAGE_SIZE)}
            # Narrow high-volume targeted terms to collectible card singles.
            # Broad Pokémon sweep also covers vintage lots / other categories.
            if target:
                params["category_ids"] = config["card_category_id"]
            url = "https://api.ebay.com/buy/browse/v1/item_summary/search?" + urllib.parse.urlencode(params)
            response = request_json(url, headers=headers)
            items = response.get("itemSummaries") or []
            if not items:
                break
            signature = tuple(i.get("itemId") for i in items)
            if signature in visited:
                raise RuntimeError(f"eBay repeated a search page for {query!r}")
            visited.add(signature)
            for item in items:
                if valid_item(item,config,now,mode,target):
                    if mode == "vintage":
                        created = item.get("itemCreationDate") or item.get("itemOriginDate")
                        if created and not since <= parse_date(created) <= now:
                            continue
                    unique[item["itemId"]] = item
            print(f"{mode}: {query!r}, page {page+1}: {len(items)}")
            if len(items) < PAGE_SIZE:
                break
            if page == API_LIMIT-1:
                complete = False
                print(f"WARNING: eBay result limit reached for {query!r}")
            elif "total" in response and (page+1)*PAGE_SIZE >= response["total"]:
                break
    return list(unique.values()), complete


def search(access_token, config, now):
    items, complete = scan(access_token,config,now,"auctions")
    if not complete:
        raise RuntimeError("Auction search incomplete (API result limit)")
    return sorted(items,key=lambda i:i.get("itemEndDate",""))


def search_vintage(access_token, config, now, since=None):
    return scan(access_token,config,now,"vintage",since or max(VINTAGE_TRACK_FROM,now-dt.timedelta(minutes=config["vintage"]["initial_lookback_minutes"])))


def seller_label(item):
    seller = item.get("seller") or {}
    count, percent = seller.get("feedbackScore"), seller.get("feedbackPercentage")
    try:
        count, percent = int(count), float(percent)
        if count < 0 or not 0 <= percent <= 100:
            raise ValueError()
    except (ValueError,TypeError):
        return "⚠️ Verkäuferbewertungen nicht verfügbar"
    return f"{percent:.1f}% positiv · {count} Bewertungspunkte"


def load_state(path):
    if not path.exists():
        return {'seen': {}}
    state = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(state.get('seen'), dict):
        raise ValueError('Invalid state file')
    return state


def save_state(path, state):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False, sort_keys=True) + '\n', encoding='utf-8')
    tmp.replace(path)


def discord(item, url, vintage=False):
    price = item.get("currentBidPrice") or item.get("price") or {}
    end = parse_date(item["itemEndDate"]) if item.get("itemEndDate") else None
    image = item.get("image") or {}
    auction = "AUCTION" in item.get("buyingOptions", []) or not vintage
    collection = rules.vintage_collection(item.get("title") or "")
    mode = "VINTAGE WATCH" if vintage else "AUCTION WATCH"
    if collection:
        mode = "📚 VINTAGE COLLECTION" + (" / AUCTION" if not vintage else "")
    stamp = int(end.timestamp()) if end else None
    embed = {
        "author": {"name": f"EBAY / {mode}"},
        "title": str(item.get("title", "Pokémon"))[:256],
        "url": item["itemWebUrl"],
        "color": 0x7C64B8 if collection else (0xC69B55 if vintage else 0x348C82),
        "fields": [
            {"name": "💰 Aktuelles Gebot" if auction else "💰 Sofortkauf",
             "value": f"**{price.get('value','?')} {price.get('currency','')}**", "inline": True},
            {"name": "🔨 Gebote" if auction else "🏷️ Angebotsart",
             "value": str(item.get("bidCount","Unbekannt")) if auction else "Festpreis", "inline": True},
            {"name": "⏳ Endet", "value": f"<t:{stamp}:R>\n<t:{stamp}:f>" if stamp else "Offen / nicht verfügbar", "inline": False},
            {"name": "👤 Verkäufer", "value": seller_label(item), "inline": False},
            {"name": "📍 Standort", "value": (item.get("itemLocation") or {}).get("country","?"), "inline": True},
            {"name": "🔗 Angebot", "value": f"[Auf eBay ansehen]({item['itemWebUrl']})", "inline": False},
        ],
        "footer": {"text":"Pokémon Marketplace Monitor • ohne Versand und Gebühren"}
    }
    created = item.get("itemCreationDate") or item.get("itemOriginDate")
    if vintage and created:
        started = int(parse_date(created).timestamp())
        embed["fields"].insert(2,{"name":"🆕 Eingestellt","value":f"<t:{started}:R>\n<t:{started}:f>","inline":False})
    if image.get("imageUrl","").startswith("https://"):
        embed["image"] = {"url":image["imageUrl"]}
    payload = json.dumps({'embeds': [embed], 'allowed_mentions': {'parse': []}}).encode()
    for attempt in range(4):
        req = urllib.request.Request(url, data=payload, method='POST', headers={'Content-Type': 'application/json', 'User-Agent': 'PokemonAuctionMonitor/1.0'})
        try:
            with urllib.request.urlopen(req, timeout=25) as resp:
                if resp.status not in (200, 204):
                    raise RuntimeError(f'Discord HTTP {resp.status}')
                return
        except urllib.error.HTTPError as exc:
            if exc.code == 429 and attempt < 3:
                try:
                    wait = float(json.loads(exc.read()).get('retry_after', 2))
                except (ValueError, TypeError):
                    wait = 2
                time.sleep(min(max(wait, 1), 30))
                continue
            raise RuntimeError(f'Discord returned HTTP {exc.code}') from None
    raise RuntimeError('Discord rate limit retries exhausted')


def run_vintage(access_token, config, now, state, path, dry_run=False):
    last = state.get('vintage_last_success')
    since = max(VINTAGE_TRACK_FROM, parse_date(last) - VINTAGE_OVERLAP) if last else max(VINTAGE_TRACK_FROM, now - dt.timedelta(minutes=config['vintage']['initial_lookback_minutes']))
    print(f'Vintage scan window: {utc_string(since)} -> {utc_string(now)}')
    items, complete = search_vintage(access_token, config, now, since)
    print(f'Vintage matching listings: {len(items)}')
    if dry_run:
        for item in items[:15]:
            print(f"- {item.get('title', '')}: {item.get('itemWebUrl')}")
        return
    webhook = os.environ.get('DISCORD_WEBHOOK_VINTAGE')
    if not webhook:
        raise RuntimeError('DISCORD_WEBHOOK_VINTAGE missing')
    seen = state.setdefault('vintage_seen', {})
    for item in sorted(items, key=lambda i: i.get('itemCreationDate') or i.get('itemOriginDate') or ''):
        key = item['itemId']
        if key in seen:
            continue
        created = item.get('itemCreationDate') or item.get('itemOriginDate')
        # The API start-date filter is authoritative. If a date is present,
        # also enforce the interval locally to prevent historical alerts.
        if created and not since <= parse_date(created) <= now:
            continue
        discord(item, webhook, vintage=True)
        seen[key] = utc_string(now)
        save_state(path, state)
    if not complete:
        raise RuntimeError('Vintage catch-up incomplete; saved delivered IDs but retained last successful scan')
    state['vintage_initialized'] = True
    state['vintage_last_success'] = utc_string(now)
    save_state(path, state)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--test-ebay', action='store_true')
    parser.add_argument('--test-discord', action='store_true')
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    config = load_config()
    if args.test_discord:
        webhook = os.environ['DISCORD_WEBHOOK_URL']
        discord({'title': '✅ Pokémon Monitor – Discord-Verbindung erfolgreich', 'itemId': 'test', 'itemWebUrl': 'https://www.ebay.de/', 'itemEndDate': utc_string(dt.datetime.now(UTC) + dt.timedelta(hours=1)), 'bidCount': 1}, webhook)
        if os.environ.get('DISCORD_WEBHOOK_VINTAGE'):
            discord({'title': 'Vintage – Discord test', 'itemWebUrl': 'https://www.ebay.de/'}, os.environ['DISCORD_WEBHOOK_VINTAGE'], vintage=True)
        print('Discord test successful')
        return
    access_token = token()
    now = dt.datetime.now(UTC)
    path = ROOT / 'data' / 'seen.json'
    state = load_state(path)
    if args.test_ebay or args.dry_run:
        items = search(access_token, config, now)
        print(f'eBay API OK. Matching auctions: {len(items)}')
        for item in items[:15]:
            print(f"- {item.get('title', '')}: {item.get('itemWebUrl')}")
        run_vintage(access_token, config, now, state, None, dry_run=True)
        return
    webhook = os.environ['DISCORD_WEBHOOK_URL']
    # Keep entries for 30 days, so repeated searches won't re-alert during a listing's lifetime.
    cutoff = now - dt.timedelta(days=30)
    state['seen'] = {key: stamp for key, stamp in state['seen'].items() if parse_date(stamp) >= cutoff}
    failures = []
    try:
        items = search(access_token, config, now)
        new = [item for item in items if item["itemId"] not in state["seen"]]
        print(f"New matching auctions: {len(new)}")
        for item in new:
            discord(item,webhook)
            state["seen"][item["itemId"]] = utc_string(now)
            save_state(path,state)
    except Exception as exc:
        failures.append("auctions")
        print(f"ERROR: auctions: {exc}")
    try:
        run_vintage(access_token, config, now, state, path)
    except Exception as exc:
        failures.append("vintage")
        print(f"ERROR: vintage: {exc}")
    if failures:
        raise RuntimeError("Failed scans: " + ", ".join(failures))


if __name__ == '__main__':
    try:
        main()
    except (KeyError, ValueError, RuntimeError, urllib.error.URLError) as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        sys.exit(1)
