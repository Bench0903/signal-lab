# eBay Pokémon Auction Monitor

Searches eBay Germany every ~30 minutes for auctions with at least one bid ending within 2 hours. Sends Discord embeds with images, bid count, price, time remaining, and clickable eBay links. Only sends each listing once. No external Python dependencies.

## 1. Security first

**Rotate the Discord webhook previously pasted into chat.** In Discord: Server Settings → Integrations → Webhooks → delete the old webhook and create a replacement. Never commit secrets to the repository. If an eBay Cert ID was exposed, regenerate it too.

## 2. Create GitHub repository

Create a **private** GitHub repository (for example `ebay-pokemon-monitor`). Upload the **contents** of this project, including `.github/workflows/monitor.yml` and `data/seen.json`, to the repository's default branch. Alternatively use `git init`, `git add .`, `git commit`, and `git push`.

GitHub repository → **Settings → Secrets and variables → Actions → New repository secret**. Add these secrets (exact names):

| Name | Value |
|---|---|
| `EBAY_CLIENT_ID` | eBay Production App ID |
| `EBAY_CLIENT_SECRET` | eBay Production Cert ID (secret) |
| `DISCORD_WEBHOOK_URL` | Newly rotated Discord webhook URL |

Dev ID is not required. Never put secrets in `config.json`.

In **Settings → Actions → General → Workflow permissions**, select **Read and write permissions** if available. Organization/repository policies may prevent this; the workflow requires `contents: write` to persist notification history. Ensure GitHub Actions is enabled. GitHub schedules use UTC and may be delayed; this is not a real-time alert service.

## 3. Test before enabling alerts

Go to **Actions → eBay Pokemon Auction Monitor → Run workflow** and choose:

1. `test-ebay`: authenticates with eBay and searches real listings, **without sending Discord notifications or modifying history**.
2. `test-discord`: sends one clearly labeled test message, **without querying eBay or modifying history**.
3. `dry-run`: prints matching auctions but sends nothing.
4. `run`: sends notifications for unseen matches and records their IDs.

The schedule runs `run` automatically at UTC minutes 07 and 37 each hour. The first live run may send many matches already underway. Each later run alerts only on newly eligible items. If a message delivery fails, the failed item is not marked as delivered; successfully sent items are recorded before the failure. GitHub commits the saved state even on a partially failed run.

## 4. Customize filters

Edit `config.json`:

- `searches`: list of search phrases, e.g. `["pokemon ex", "pokemon psa", "pokemon bgs"]`.
- `min_bids`: minimum bid count, e.g. `1`, `3`, or `10`.
- `ending_within_hours`: auction must end within this many hours, e.g. `2`.
- `max_price`: `null` for no limit, or number in EUR, e.g. `300`.
- `max_pages_per_search`: maximum 200-item pages per search. Increase for broad searches, mindful of eBay rate limits.

For narrow search terms, not every listing will match; broad searches can exceed pagination limits. Search results depend on eBay API indexing, availability and developer permissions. The app only queries `EBAY_DE`; it is not a worldwide search.

## 5. Local tests

```bash
python3 -m unittest discover -s tests -v
```

For local API testing, set environment variables through your shell or a private `.env` loader (not included), then run `python3 monitor.py --test-ebay`.

## Limitations

- **API access is not guaranteed by creating Production keys**. eBay may require additional Browse API eligibility/approval; an HTTP 403 response needs investigation in the eBay developer portal.
- GitHub Actions cron can run late or be skipped under load. For time-critical bidding, use a continuously running host.
- GitHub can disable scheduled workflows after prolonged inactivity in some repositories; check the Actions tab periodically.
- GitHub's default branch must allow workflow commits. Branch protection/rulesets can prevent state persistence; adjust repository policy or use a dedicated state store.
- If a run is interrupted after Discord accepts a message but before the state commit, a duplicate alert is possible. The state protects against ordinary repeated scans, not guaranteed exactly-once delivery.
- A listing newly eligible between scans can end before the next scan and will not be seen.
- eBay API `currentBidPrice` may not be present; the monitor falls back to `price` when available.

## Documentation

- [eBay Browse API](https://developer.ebay.com/api-docs/buy/browse/resources/item_summary/methods/search)
- [eBay Browse field filters](https://developer.ebay.com/api-docs/buy/static/ref-buy-browse-filters.html)
- [GitHub Actions schedule](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule)
