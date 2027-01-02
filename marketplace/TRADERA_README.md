# Tradera Pokémon Monitor

Read-only Tradera REST v4 integration. Uses Tradera's official API, **not** screen scraping, and never bids.

## What it checks
- `vintage`: new Pokémon listings matching the shared favorite-card and rare-promo rules, no price floor. A persistent successful-scan cursor with a 10-minute overlap avoids historical-stock alerts.
- `auctions`: Pokémon auctions ending within 12 hours with **at least one bid and an existing bid of at least €50**, converted to SEK with the ECB daily reference rate. Matching auctions are alerted once; listings crossing the threshold in a later scan can still alert.

The shared [rare-promo watchlist](RARE_PROMOS.md) is active on both platforms. Seller ratings are displayed, not used as exclusion thresholds.

Each filter posts to its own Discord webhook. Results include Tradera listing URLs, current price, bid count and relative end time. The scan repeats every 15 minutes via `.github/workflows/tradera-monitor.yml`, with pagination and persistent ID state.

## Credentials
Create a Tradera developer application at https://api.tradera.com/register .
In GitHub → Settings → Secrets and variables → Actions, set:
- `TRADERA_APP_ID` — developer application ID
- `TRADERA_APP_KEY` — developer application key
- `DISCORD_WEBHOOK_TRADERA_VINTAGE` — webhook URL for new vintage items
- `DISCORD_WEBHOOK_TRADERA_AUCTIONS` — webhook URL for near-ending auctions

Do **not** paste these into commits. User ID, Public Key and User Token are **not** required for this read-only monitor.

## Launch and troubleshooting
Run Actions → Tradera Monitor → Run workflow once after entering secrets.
Live API testing requires credentials. `python -m unittest discover -s marketplace -p 'test_*.py'` runs local logic checks without credentials.

Note: Tradera's official [REST getting started guide](https://api.tradera.com/documentation/rest-getting-started) currently states most endpoints allow **10,000 calls per method per rolling 24-hour window**; older example plugins mention 100 calls, which Tradera explicitly says is outdated. The exact assigned limit may vary.

The Tradera [AI Marketplace](https://github.com/tradera/ai-marketplace) supplies Claude Code / Cursor development skills, not a running monitoring service or an API key. We use its authentication guidance and the actual [OpenAPI v4 schema](https://api.tradera.com/v4/swagger/v4/swagger.json).

## Constraints
- Keyword matching uses titles. Some older cards lacking a vintage keyword or set/year in the title may be missed; broadening categories or search terms can improve recall after viewing live results.
- New listings are found by checking newest results. New listings paginate to the actual timestamp boundary. Targeted/group/category auction searches paginate until the time horizon or the end of results; other auction queries retain their existing page guard.
- Results that appear and disappear between scans can be missed; GitHub scheduled jobs are best-effort.
- No market value or deal alerts, and no automated bidding.
