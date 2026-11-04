import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import monitor

class MonitorTests(unittest.TestCase):
    def test_state_roundtrip(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'seen.json'
            monitor.save_state(path, {'seen': {'a': '2026-11-04T10:00:00.000Z'}})
            self.assertIn('a', monitor.load_state(path)['seen'])

    def test_search_filters_and_deduplicates(self):
        now = dt.datetime(2026, 11, 4, 10, tzinfo=dt.timezone.utc)
        good = {'itemId': '1', 'itemWebUrl': 'https://www.ebay.de/itm/1', 'buyingOptions': ['AUCTION'], 'bidCount': 3, 'itemEndDate': '2026-11-04T11:00:00Z'}
        bad = dict(good, itemId='2', bidCount=0)
        config = {'searches': ['pokemon', 'pokemon ex'], 'min_bids': 1, 'ending_within_hours': 2, 'marketplace': 'EBAY_DE', 'max_pages_per_search': 1, 'max_price': None}
        with patch.object(monitor, 'request_json', return_value={'itemSummaries': [good, bad]}):
            self.assertEqual([x['itemId'] for x in monitor.search('token', config, now)], ['1'])

if __name__ == '__main__':
    unittest.main()
