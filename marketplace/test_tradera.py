import unittest
from unittest.mock import patch
from datetime import datetime, timezone, timedelta
from tradera import eligible, search, vintage, scan_vintage, vintage_cutoff, VINTAGE_TRACK_FROM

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

class VintageIncrementalTests(unittest.TestCase):
    NOW = VINTAGE_TRACK_FROM + timedelta(minutes=45)
    def item(self, key, title="Mew Goldstar? d 101/101 Dragon Frontiers Pokémonkarte"):
        return listing(id=key, shortDescription=title, endDate=(self.NOW+timedelta(days=20)).isoformat())

    def run_scan(self, state, pages, dates, notify_error=None, seller=True):
        calls = []
        def api(path, data=None):
            calls.append((path,data))
            if path == "search/advanced":
                page = data["pageNumber"]
                return {"items":pages[page-1],"totalNumberOfPages":len(pages),"errors":[]}
            return {"startDate": dates[int(path.split("/")[-1])].isoformat()}
        with patch("tradera.VINTAGE_SEARCHES", (("pokemon",0),)), \
                patch("tradera.api",side_effect=api), \
                patch("tradera.save"), \
                patch("tradera.seller_feedback",return_value=(seller,"ok")), \
                patch("tradera.notify",side_effect=notify_error) as notify:
            scan_vintage(state,11.5,self.NOW,{})
            return calls,[call.args[0]["id"] for call in notify.call_args_list]

    def test_exact_mew_title_and_real_timestamp_without_search_start(self):
        state={"vintage_last_success":(self.NOW-timedelta(minutes=15)).isoformat()}
        calls, sent=self.run_scan(state,[[self.item(9),self.item(8)]],
            {9:self.NOW-timedelta(minutes=2),8:self.NOW-timedelta(days=1)})
        self.assertEqual(sent,[9])
        self.assertEqual(state["vintage_last_success"],self.NOW.isoformat())
        self.assertIn(("items/9",None),calls)

    def test_deployment_no_old_stock(self):
        state={"vintage":{}}
        _, sent=self.run_scan(state,[[self.item(11),self.item(10)]],
            {11:VINTAGE_TRACK_FROM+timedelta(seconds=1),10:VINTAGE_TRACK_FROM-timedelta(seconds=1)})
        self.assertEqual(sent,[11])

    def test_late_run_no_30_minute_cutoff_and_dedup(self):
        state={"vintage_last_success":VINTAGE_TRACK_FROM.isoformat(),"vintage":{"21":(self.NOW+timedelta(days=1)).isoformat()}}
        _, sent=self.run_scan(state,[[self.item(21),self.item(20)]],
            {21:self.NOW-timedelta(minutes=2),20:VINTAGE_TRACK_FROM+timedelta(minutes=1)})
        self.assertEqual(sent,[20])

    def test_dynamic_pages_no_notification_cap_or_old_inventory(self):
        state={"vintage_last_success":VINTAGE_TRACK_FROM.isoformat()}
        pages=[[self.item(k) for k in range(1,41)], [self.item(41),self.item(42)],[self.item(43)]]
        dates={k:self.NOW-timedelta(minutes=2) for k in range(1,42)}
        dates.update({42:VINTAGE_TRACK_FROM-timedelta(days=1),43:VINTAGE_TRACK_FROM-timedelta(days=2)})
        calls,sent=self.run_scan(state,pages,dates)
        self.assertEqual(len(sent),41)
        self.assertEqual(len([c for c in calls if c[0]=="search/advanced"]),2)

    def test_failed_delivery_does_not_advance(self):
        old=VINTAGE_TRACK_FROM.isoformat()
        state={"vintage_last_success":old}
        with self.assertRaises(RuntimeError):
            self.run_scan(state,[[self.item(1)]],{1:self.NOW-timedelta(minutes=1)},RuntimeError("discord down"))
        self.assertEqual(state["vintage_last_success"],old)

    def test_seller_filter_retained(self):
        state={}
        _,sent=self.run_scan(state,[[self.item(1)]],{1:self.NOW-timedelta(minutes=1)},seller=False)
        self.assertEqual(sent,[])

    def test_category_title_and_vintage_sets(self):
        self.assertTrue(eligible(self.item(1,"Mew Goldstar Dragon Frontiers"),"vintage",11.5,self.NOW,True))
        self.assertTrue(eligible(self.item(2,"Pokémonkarte Crystal Guardians"),"vintage",11.5,self.NOW))
        self.assertFalse(eligible(self.item(3,"Pokemon Skyridge non-holo"),"vintage",11.5,self.NOW))
        self.assertFalse(eligible(self.item(4,"Pokemon Shining Fates"),"vintage",11.5,self.NOW))

if __name__=="__main__":
    unittest.main()

