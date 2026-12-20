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
    assert 1 <= int(config['max_pages_per_search']) <= 20
    return config


def search(access_token, config, now):
    horizon = now + dt.timedelta(hours=float(config['ending_within_hours']))
    filters = ','.join([
        'buyingOptions:{AUCTION}',
        f"bidCount:[{int(config['min_bids'])}]",
        f'itemEndDate:[{utc_string(now)}..{utc_string(horizon)}]',
    ])
    headers = {'Authorization': f'Bearer {access_token}', 'X-EBAY-C-MARKETPLACE-ID': config['marketplace'], 'Accept': 'application/json'}
    unique = {}
    for term in config['searches']:
        for page in range(int(config['max_pages_per_search'])):
            params = {'q': term, 'filter': filters, 'sort': 'endingSoonest', 'limit': '200', 'offset': str(page * 200)}
            url = 'https://api.ebay.com/buy/browse/v1/item_summary/search?' + urllib.parse.urlencode(params)
            data = request_json(url, headers=headers)
            items = data.get('itemSummaries', [])
            for item in items:
                if not item.get('itemId') or not item.get('itemWebUrl'):
                    continue
                if 'AUCTION' not in item.get('buyingOptions', []):
                    continue
                if int(item.get('bidCount', 0)) < int(config['min_bids']):
                    continue
                # EU-only: exclude UK and all non-EU locations
                location = item.get("itemLocation") or {}
                country = (location.get("country") or "").upper()

                allowed = config.get("allowed_countries", [])

                if country not in allowed:
                    continue
                end = item.get('itemEndDate')
                if not end or not now < parse_date(end) <= horizon:
                    continue
                price = item.get('currentBidPrice') or {}
                if config.get('min_price') is not None:
                    if price.get('currency') != 'EUR' or float(price.get('value', 0)) < float(config['min_price']):
                        continue
                if config.get('max_price') is not None:
                    if price.get('currency') != 'EUR' or float(price.get('value', float('inf'))) > float(config['max_price']):
                        continue
                unique[item['itemId']] = item
            if len(items) < 200:
                break
    return sorted(unique.values(), key=lambda i: i.get('itemEndDate', ''))


def search_vintage(access_token, config, now, since=None):
    vintage = config['vintage']
    since = since or now - dt.timedelta(minutes=vintage['initial_lookback_minutes'])
    date_filter = f'itemStartDate:[{utc_string(since)}..{utc_string(now)}]'
    headers = {'Authorization': f'Bearer {access_token}', 'X-EBAY-C-MARKETPLACE-ID': config['marketplace'], 'Accept': 'application/json'}
    unique = {}
    complete = True
    for term in vintage['searches']:
        for page in range(50):  # Browse API allows up to 10,000 results per query.
            params = {'q': term, 'filter': 'buyingOptions:{FIXED_PRICE|AUCTION},' + date_filter, 'sort': 'newlyListed', 'limit': '200', 'offset': str(page * 200)}
            url = 'https://api.ebay.com/buy/browse/v1/item_summary/search?' + urllib.parse.urlencode(params)
            response = request_json(url, headers=headers)
            items = response.get('itemSummaries', [])
            for item in items:
                if not item.get('itemId') or not item.get('itemWebUrl'):
                    continue
                country = ((item.get('itemLocation') or {}).get('country') or '').upper()
                if country not in config['allowed_countries']:
                    continue
                title = item.get('title', '').lower()
                # Strict title filter for the three e-Reader holo searches.
                if re.search(r'\b(?:expedition|aquapolis|skyridge)\b', term, re.I):
                    if not re.search(r'\b(?:holo|holofoil|holographic)\b', title):
                        continue
                    if re.search(r'\b(?:non[\s-]*holo|no[\s-]*holo|not[\s-]*holo|reverse|rev[\s.-]*holo)\b', title):
                        continue
                if any(re.search(r'\b' + re.escape(word) + r'\b', title) for word in vintage['exclude_words']):
                    continue
                unique[item['itemId']] = item
            print(f'Vintage query {term}: page {page + 1}, {len(items)} results')
            if len(items) < 200:
                break
            # The API restricts the result set to the catch-up interval; do not
            # stop early just because a page has already-notified IDs.
            if page == 49:
                complete = False
                print(f'WARNING: eBay result limit reached for {term}; catch-up cursor will not advance')
    return list(unique.values()), complete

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
    price = item.get('currentBidPrice') or item.get('price') or {}
    end = parse_date(item['itemEndDate']) if item.get('itemEndDate') else None
    minutes = max(0, int((end - dt.datetime.now(UTC)).total_seconds() / 60)) if end else 0
    image = item.get('image') or {}
    embed = {
        'title': str(item.get('title', 'eBay-Auktion'))[:256],
        'url': item['itemWebUrl'],
        'color': 0x3B82F6,
        'fields': [
            {'name': 'Aktuelles Gebot', 'value': f"{price.get('value', '?')} {price.get('currency', '')}", 'inline': True},
            {'name': 'Gebote', 'value': str(item.get('bidCount', '?')), 'inline': True},
            {'name': 'Restlaufzeit', 'value': f'{minutes} Min.', 'inline': True},
            {'name': 'Ende (UTC)', 'value': end.strftime('%d.%m.%Y %H:%M') if end else '?', 'inline': True},
        ],
        'footer': {'text': 'eBay Pokémon Auction Monitor'},
    }
    if vintage:
        embed['color'] = 0x8B5CF6
        embed['footer'] = {'text': 'eBay Vintage PSA Monitor'}
        embed['fields'] = [
            {'name': 'Preis', 'value': f"{price.get('value', '?')} {price.get('currency', '')}", 'inline': True},
            {'name': 'Artikelstandort', 'value': (item.get('itemLocation') or {}).get('country', '?'), 'inline': True},
            {'name': 'Angebotstyp', 'value': ' / '.join(item.get('buyingOptions', [])) or '?', 'inline': True},
        ]
    if image.get('imageUrl', '').startswith('https://'):
        embed['thumbnail'] = {'url': image['imageUrl']}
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
    since = parse_date(last) - dt.timedelta(minutes=30) if last else now - dt.timedelta(minutes=config['vintage']['initial_lookback_minutes'])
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
            discord({'title': 'Vintage PSA – Discord test', 'itemWebUrl': 'https://www.ebay.de/'}, os.environ['DISCORD_WEBHOOK_VINTAGE'], vintage=True)
        print('Discord test successful')
        return
    access_token = token()
    now = dt.datetime.now(UTC)
    items = search(access_token, config, now)
    print(f'eBay API OK. Matching auctions: {len(items)}')
    if args.test_ebay or args.dry_run:
        for item in items[:15]:
            print(f"- {item.get('title', '')}: {item.get('itemWebUrl')}")
        run_vintage(access_token, config, now, {}, None, dry_run=True)
        return
    webhook = os.environ['DISCORD_WEBHOOK_URL']
    path = ROOT / 'data' / 'seen.json'
    state = load_state(path)
    # Keep entries for 30 days, so repeated searches won't re-alert during a listing's lifetime.
    cutoff = now - dt.timedelta(days=30)
    state['seen'] = {key: stamp for key, stamp in state['seen'].items() if parse_date(stamp) >= cutoff}
    new = [item for item in items if item['itemId'] not in state['seen']]
    print(f'New matching auctions: {len(new)}')
    # Mark each item only AFTER successful delivery. Save immediately for partial-failure recovery.
    for item in new:
        discord(item, webhook)
        state['seen'][item['itemId']] = utc_string(now)
        save_state(path, state)
        print(f"Notified: {item['itemId']}")
    save_state(path, state)
    run_vintage(access_token, config, now, state, path)


if __name__ == '__main__':
    try:
        main()
    except (KeyError, ValueError, RuntimeError, urllib.error.URLError) as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        sys.exit(1)
