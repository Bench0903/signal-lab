# Pokémon Marketplace Monitor — eBay & Tradera

Both monitors use the same title policy, original favorite-card catalog and
rare-promo watchlist. They send separate Discord alerts for new vintage/target
listings and near-ending auctions. No bidding or purchasing is automated.

| Setting | eBay | Tradera |
|---|---|---|
| Schedule (UTC minutes) | 02, 17, 32, 47 | 07, 22, 37, 52 |
| Auctions | At least 1 bid, current bid ≥ €50, ends within 12 h | Same, SEK converted to EUR |
| New listings | No minimum price; auction and buy-it-now | Same |
| Region | EBAY_DE marketplace, EU item locations only (no UK) | Tradera |
| Card filters | Shared rules, both channels | Shared rules, both channels |
| Seller feedback | Display, do not exclude low/missing feedback | Display, do not exclude low/missing feedback |

The 22 favorite Pokémon, approved 268 card IDs, vintage collections, original
Gold Stars, CoroCoro Mew, Poncho Pikachu, Masaki and Munch remain active.
The expanded [rare-promo watchlist](marketplace/RARE_PROMOS.md) adds further
Japanese and English releases without requiring a favorite Pokémon or grading.
The general product/accessory/reprint exclusions remain. Listing titles and API
metadata are indicators, not authentication or market-value verification.

## eBay setup

Existing secrets remain unchanged:
- `EBAY_CLIENT_ID` and `EBAY_CLIENT_SECRET`
- `DISCORD_WEBHOOK_URL` (auctions)
- `DISCORD_WEBHOOK_VINTAGE` (new listings)

In Actions → eBay Pokemon Auction Monitor, Run workflow supports `run`,
`dry-run` and `test-ebay` (no notifications/history changes), and
`test-discord` (test notifications only). The scheduled workflow runs `run`.
The original notification histories in `data/seen.json` are retained. The
new-listing cursor is floored at 2027-01-02 09:00 UTC to prevent replay of
weeks-old stock; subsequent scans use the last successfully completed scan
with a 10-minute overlap. Each successful Discord delivery is saved before
continuing; duplicate IDs across queries are merged. The two channels have
independent histories and failure handling.

[eBay configuration](config.json) retains EU-only location filtering.
The Browse API uses batched OR searches and category 183454 (TCG singles) for
targeted searches, while the broad Pokémon query also covers collections.
Search results use dynamic pagination up to the API's 10,000-result ceiling;
the new-listing cursor does not advance on incomplete scans. No notification
count cap is imposed. API search indexing, quotas, item locations and title
wording can limit coverage. Scheduled GitHub jobs may run late.

## Tests

```bash
python3 -m unittest discover -s marketplace -p 'test_*.py' -v
python3 -m unittest discover -s tests -v
```

Local tests do not require live credentials, bid or send Discord messages.
Use Actions to verify live connectivity and check run logs for quota/cap warnings.
See [Tradera setup](marketplace/TRADERA_README.md) and [Browse API](https://developer.ebay.com/api-docs/buy/browse/resources/item_summary/methods/search).
