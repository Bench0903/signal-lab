import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import monitor
from marketplace import tradera

NOW=dt.datetime(2027,1,2,12,tzinfo=dt.timezone.utc)

def listing(**kwargs):
    item=dict(itemId="1", itemWebUrl="https://www.ebay.de/itm/1", title="Pokemon Gengar Skyridge 10/144",
              buyingOptions=["AUCTION"],bidCount=1, itemEndDate=(NOW+dt.timedelta(hours=2)).isoformat(),
              itemCreationDate=(NOW-dt.timedelta(minutes=5)).isoformat(),
              currentBidPrice={"value":"50","currency":"EUR"},itemLocation={"country":"DE"})
    item.update(kwargs)
    return item

class MonitorTests(unittest.TestCase):
    def setUp(self):
        self.config=monitor.load_config()

    def test_state_roundtrip(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'seen.json'
            monitor.save_state(path, {'seen': {'a': '2026-11-04T10:00:00.000Z'}})
            self.assertIn('a', monitor.load_state(path)['seen'])

    def test_auction_threshold_country_and_dedup(self):
        good=listing()
        bad=[listing(itemId="2",bidCount=0),listing(itemId="3",currentBidPrice={"currency":"EUR","value":"49.99"}),
             listing(itemId="4",itemLocation={"country":"GB"}),listing(itemId="5",currentBidPrice=None),
             listing(itemId="6",itemEndDate=(NOW+dt.timedelta(hours=13)).isoformat()),
             listing(itemId="7",buyingOptions=["FIXED_PRICE"])]
        with patch.object(monitor,'request_json',return_value={'itemSummaries':[good,*bad]}):
            self.assertEqual([x['itemId'] for x in monitor.search('token',self.config,NOW)],['1'])

    def test_shared_titles_and_price_floor(self):
        for title in ("Gengar Skyridge 10/144","Regice ex 001/PLAY","Daisuki Raichu 044/L-P",
                      "Pokemon POP Series 4 Deoxys","Pokémon vintage Sammlung Neo", "Pikachu W Stamp Jungle"):
            with self.subTest(title=title):
                for mode in ("auctions","vintage"):
                    t=dict(shortDescription=title, endDate=(NOW+dt.timedelta(hours=2)).isoformat(),
                           itemType="Auction",bidCount=1,maxBid=600)
                    self.assertTrue(tradera.eligible(t,mode,12,NOW))
                    self.assertTrue(monitor.valid_item(listing(title=title),self.config,NOW,mode,None))
                self.assertTrue(monitor.valid_item(listing(title=title,currentBidPrice={"value":"1","currency":"EUR"}),self.config,NOW,"vintage",None))
        for title in ("Pokemon Arbok Skyridge 1/144","Pikachu W Stamp replica","Regice ex 033/PLAY",
                      "Pokemon Charizard booster box", "Pokemon Pikachu Daisuki 019/L-P German"):
            for mode in ("auctions","vintage"):
                self.assertFalse(monitor.valid_item(listing(title=title),self.config,NOW,mode,None),title)

    def test_new_listings_no_old_stock_and_dedup(self):
        good=listing(title="Regice ex 001/PLAY")
        old=listing(itemId="old",itemCreationDate=(NOW-dt.timedelta(days=1)).isoformat())
        fixed=listing(itemId="fixed",title="Pokemon Mew 19/165",buyingOptions=["FIXED_PRICE"],itemEndDate=None,currentBidPrice=None)
        with patch.object(monitor,'request_json',return_value={'itemSummaries':[good,old,fixed]}):
            items,complete=monitor.search_vintage('token',self.config,NOW,NOW-dt.timedelta(minutes=15))
        self.assertTrue(complete)
        self.assertEqual({x["itemId"] for x in items},{"1","fixed"})

    def test_partial_delivery_retains_cursor_and_ids(self):
        old=(NOW-dt.timedelta(minutes=30)).isoformat()
        state={"seen":{},"vintage_last_success":old}
        with tempfile.TemporaryDirectory() as folder, patch.dict("os.environ",{"DISCORD_WEBHOOK_VINTAGE":"test"}), \
             patch.object(monitor,"search_vintage",return_value=([listing(),listing(itemId="2")],True)), \
             patch.object(monitor,"discord",side_effect=[None,RuntimeError("failed")]):
            path=Path(folder)/"seen.json"
            with self.assertRaises(RuntimeError): monitor.run_vintage("token",self.config,NOW,state,path)
            saved=monitor.load_state(path)
            self.assertEqual(saved["vintage_last_success"],old)
            self.assertEqual(set(saved["vintage_seen"]),{"1"})

    def test_feedback_and_group_queries(self):
        self.assertIn("90.0%",monitor.seller_label({"seller":{"feedbackScore":2,"feedbackPercentage":"90"}}))
        self.assertIn("nicht verfügbar",monitor.seller_label({}))
        queries=list(monitor.query_plan(self.config))
        self.assertLess(len(queries),25)
        self.assertTrue(all(len(q)<=95 for q,_ in queries))
        self.assertTrue(any("daisuki" in q for q,_ in queries))
        self.assertTrue(any("rumble" in q for q,_ in queries))

if __name__ == '__main__':
    unittest.main()
