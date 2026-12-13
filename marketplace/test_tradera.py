import unittest
from unittest.mock import patch
from datetime import datetime, timezone, timedelta
from tradera import eligible, search, vintage

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
def listing(**kwargs):
    base = dict(id=1, shortDescription="Pokemon Gold Star PSA 8",
                endDate=(NOW+timedelta(hours=2)).isoformat(), itemType="Auction",
                isEnded=False, bidCount=1, maxBid=600)
    base.update(kwargs)
    return base

class MonitorTests(unittest.TestCase):
    def test_vintage_terms(self):
        self.assertTrue(vintage("Pokemon Expedition Holo 2002"))
        self.assertFalse(vintage("Pokemon Aquapolis Non Holo"))
        self.assertTrue(vintage("Pokémon Goldstar"))
        self.assertFalse(vintage("Pokemon Scarlet Violet 2024"))

    def test_auction_bid_threshold(self):
        self.assertTrue(eligible(listing(), "auctions", 11.5, NOW))
        self.assertFalse(eligible(listing(bidCount=0), "auctions", 11.5, NOW))
        self.assertFalse(eligible(listing(maxBid=540), "auctions", 11.5, NOW))
        self.assertFalse(eligible(listing(endDate=(NOW+timedelta(hours=13)).isoformat()), "auctions", 11.5, NOW))
        self.assertFalse(eligible(listing(itemType="PureBuyItNow"), "auctions", 11.5, NOW))

    def test_search_stops_at_previously_scanned_page(self):
        items = [listing(id=1), listing(id=2)]
        with patch("tradera.api", return_value={"items":items, "totalNumberOfPages":5, "errors":[]}) as api:
            returned = list(search("pokemon", "vintage", 11.5, NOW, {"1","2"}))
            self.assertEqual(len(returned), 2)
            self.assertEqual(api.call_count, 1)

    def test_new_listing_scanned_even_when_followed_by_old(self):
        items = [listing(id=3), listing(id=2)]
        with patch("tradera.api", side_effect=[
            {"items":items, "totalNumberOfPages":2, "errors":[]},
            {"items":[listing(id=1)], "totalNumberOfPages":2, "errors":[]}
        ]) as api:
            returned = list(search("pokemon", "vintage", 11.5, NOW, {"1","2"}))
            self.assertEqual([x["id"] for x in returned], [3,2,1])
            self.assertEqual(api.call_count, 2)

if __name__=="__main__":
    unittest.main()
