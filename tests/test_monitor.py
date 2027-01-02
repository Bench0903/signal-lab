import datetime as dt
import json
from urllib.parse import urlsplit, parse_qs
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
        self.assertTrue(all(len(q.encode('utf-8'))<=95 for q,_ in queries))
        self.assertTrue(any("daisuki" in q for q,_ in queries))
        self.assertTrue(any("rumble" in q for q,_ in queries))

    def too_large(self):
        return monitor.EbayHTTPError(400,"api.ebay.com",json.dumps({"errors":[{"errorId":12023,"message":"Too large"}]}))

    def test_api_12023_splits_or_queries_both_modes(self):
        query="(gengar,munch,masaki,リザードン)"
        wanted=[listing(itemId="1",title="Gengar Skyridge 10/144"),
                listing(itemId="2",title="Rowlet Munch"),
                listing(itemId="3",title="Alakazam Masaki")]
        for mode in ("auctions","vintage"):
            calls=[]
            def api(url, **kwargs):
                params=parse_qs(urlsplit(url).query)
                q=params.get("q",[""])[0]
                calls.append(q)
                self.assertEqual(params["category_ids"],["183454"])
                if q==query:
                    raise self.too_large()
                if q=="(gengar,munch)":
                    return {"itemSummaries":wanted[:2]}
                if q=="(masaki,リザードン)":
                    return {"itemSummaries":wanted[1:]}
                self.fail(f"unexpected search {q}")
            with patch.object(monitor,"query_plan",return_value=[(query,"shared")]), patch.object(monitor,"request_json",side_effect=api):
                items,complete=monitor.scan("token",self.config,NOW,mode,NOW-dt.timedelta(minutes=30))
            self.assertTrue(complete)
            self.assertEqual({i["itemId"] for i in items},{"1","2","3"})
            self.assertEqual(calls,[query,"(gengar,munch)","(masaki,リザードン)"])

    def test_oversized_single_targeted_keyword_category_fallback(self):
        queries=[("pokemon",None),("リザードン","shared"),("masaki","shared")]
        calls=[]
        def api(url, **kwargs):
            params=parse_qs(urlsplit(url).query)
            q=params.get("q",[None])[0]
            calls.append(q)
            if q=="pokemon":
                return {"itemSummaries":[listing()]}
            if q=="リザードン":
                raise self.too_large()
            self.assertIsNone(q)  # category-only recovery covers later searches
            self.assertEqual(params["category_ids"],["183454"])
            return {"itemSummaries":[listing(),listing(itemId="2",title="Gengar Masaki"),
                                     listing(itemId="3",title="Pokemon Arbok Skyridge 1/144")]}
        with patch.object(monitor,"query_plan",return_value=queries), patch.object(monitor,"request_json",side_effect=api):
            items,complete=monitor.scan("token",self.config,NOW,"auctions")
        self.assertTrue(complete)
        self.assertEqual({i["itemId"] for i in items},{"1","2"})
        self.assertEqual(calls,["pokemon","リザードン",None])

    def test_result_limit_splits_time_and_deduplicates(self):
        first=NOW-dt.timedelta(minutes=30)
        midpoint=first+dt.timedelta(minutes=15)
        calls=[]
        def api(url, **kwargs):
            params=parse_qs(urlsplit(url).query)
            filters=params["filter"][0]
            calls.append(filters)
            date_range=f"itemStartDate:[{monitor.utc_string(first)}..{monitor.utc_string(NOW)}]"
            if date_range in filters:
                return {"itemSummaries":[listing(),listing(itemId="2")],"total":10000}
            if f"{monitor.utc_string(first)}..{monitor.utc_string(midpoint)}" in filters:
                return {"itemSummaries":[listing()]}
            if f"{monitor.utc_string(midpoint)}..{monitor.utc_string(NOW)}" in filters:
                return {"itemSummaries":[listing(itemId="2")]}
            self.fail(f"unexpected date filter {filters}")
        with patch.object(monitor,"query_plan",return_value=[("pokemon",None)]), patch.object(monitor,"PAGE_SIZE",2), patch.object(monitor,"request_json",side_effect=api):
            items,complete=monitor.scan("token",self.config,NOW,"vintage",first)
        self.assertTrue(complete)
        self.assertEqual({i["itemId"] for i in items},{"1","2"})
        self.assertEqual(len(calls),3)

    def test_other_http_errors_not_silenced(self):
        error=monitor.EbayHTTPError(401,"api.ebay.com","Unauthorized")
        with patch.object(monitor,"request_json",side_effect=error):
            with self.assertRaises(monitor.EbayHTTPError):
                monitor.scan("token",self.config,NOW,"auctions")

    def test_unrecoverable_result_size_keeps_successes_and_reports_incomplete(self):
        queries=[("gengar","shared"),("munch","shared"),("masaki","shared")]
        def api(url, **kwargs):
            params=parse_qs(urlsplit(url).query)
            q=params.get("q",[None])[0]
            if q in (None,"munch"):
                raise self.too_large()
            return {"itemSummaries":[listing(itemId=q,title="Gengar Masaki")]}
        with patch.object(monitor,"query_plan",return_value=queries), patch.object(monitor,"request_json",side_effect=api), patch.object(monitor,"MAX_DATE_SPLITS",0):
            items,complete=monitor.scan("token",self.config,NOW,"auctions")
        self.assertFalse(complete)
        self.assertEqual({i["itemId"] for i in items},{"gengar","masaki"})

    def test_partial_auction_delivery_and_vintage_watermark(self):
        old=(NOW-dt.timedelta(minutes=30)).isoformat()
        state={"seen":{},"vintage_last_success":old}
        with tempfile.TemporaryDirectory() as folder, patch.dict("os.environ",{"DISCORD_WEBHOOK_VINTAGE":"test"}), patch.object(monitor,"scan",return_value=([listing()],False)), patch.object(monitor,"discord") as send:
            path=Path(folder)/"seen.json"
            with self.assertRaisesRegex(RuntimeError,"Auction search incomplete"):
                monitor.run_auctions("token",self.config,NOW,state,path,"test")
            self.assertEqual(set(monitor.load_state(path)["seen"]),{"1"})
            with self.assertRaisesRegex(RuntimeError,"Vintage catch-up incomplete"):
                monitor.run_vintage("token",self.config,NOW,state,path)
            saved=monitor.load_state(path)
            self.assertEqual(saved["vintage_last_success"],old)
            self.assertEqual(set(saved["vintage_seen"]),{"1"})
            self.assertEqual(send.call_count,2)

    def test_other_tcgs_and_play_keyword_collision(self):
        bad=("BBD-29 Play of the Game EN EX Foil Magic: The Gathering",
             "BBD-29 Play of the Game EN EX Foil", "29 Play of the Game Foil",
             "019 LP", "MTG 029/PLAY", "Yu-Gi-Oh Gold Star Pikachu",
             "Lorcana Victory Cup 2012", "One Piece Munch 290/SM-P")
        for mode in ("auctions","vintage"):
            for target in (None,"shared"):
                for title in bad:
                    with self.subTest(title=title,mode=mode,target=target):
                        self.assertFalse(monitor.valid_item(listing(title=title),self.config,NOW,mode,target))
                for title in ("029/PLAY","Rayquaza ex 029 PLAY Japanese","044/L-P Japanese",
                              "Alakazam Masaki","Pikachu Munch 288/SM-P","Gengar Skyridge 10/144",
                              "Trade Please","Mysterious Pearl","Victory Cup 2012"):
                    with self.subTest(title=title,mode=mode,target=target):
                        self.assertTrue(monitor.valid_item(listing(title=title),self.config,NOW,mode,target))
        # New listings intentionally still have no minimum price.
        self.assertTrue(monitor.valid_item(listing(title="Regice ex 001/PLAY",
                        currentBidPrice={"value":"3.99","currency":"EUR"}),self.config,NOW,"vintage","shared"))

if __name__ == '__main__':
    unittest.main()
