import unittest
import urllib.error
import tradera
from favorite_cards import FAVORITE_SETS, FAVORITE_SEARCH_TERMS, favorite_set_decision
from unittest.mock import patch
from datetime import datetime, timezone, timedelta
from tradera import original_poncho_pikachu, PONCHO_SEARCH_TERMS, PONCHO_PIKACHU_CARDS, corocoro_mew, COROCORO_SEARCH_TERMS, eligible, search, vintage, scan_vintage, vintage_cutoff, VINTAGE_TRACK_FROM, targeted_vintage, GOLD_STAR_CARDS, original_gold_star, PRIORITY_POKEMON, vintage_collection, notify, feedback_label, seller_feedback, main

from tradera import (MUNCH_CARDS, MASAKI_CARDS, PROMO_SEARCH_TERMS, GROUP_SEARCH_TERMS,
                     VINTAGE_SEARCHES, AUCTION_SEARCH_TERMS, original_munch, original_masaki,
                     targeted_query_matches)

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

    def run_scan(self, state, pages, dates, notify_error=None, feedback="ok"):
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
                patch("tradera.seller_feedback",return_value=feedback), \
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

    def test_no_detail_requests_for_old_tail(self):
        # A typical page contains a few new listings and hundreds of older
        # eligible cards. One confirmed old card is enough to stop this query.
        state={"vintage_last_success":(self.NOW-timedelta(minutes=15)).isoformat()}
        ids=list(range(1,241))
        dates={key:self.NOW-timedelta(days=1) for key in ids}
        dates[1]=self.NOW-timedelta(minutes=2)
        dates[2]=self.NOW-timedelta(minutes=3)
        calls,sent=self.run_scan(state,[[self.item(key) for key in ids]],dates)
        self.assertEqual(sent,[1,2])
        self.assertEqual([path for path,_ in calls if path.startswith("items/")],
                         ["items/1","items/2","items/3"])
        self.assertEqual(state["vintage_last_success"],self.NOW.isoformat())

    def test_rate_limit_retains_cursor_and_delivered_ids(self):
        old=(self.NOW-timedelta(minutes=15)).isoformat()
        state={"vintage_last_success":old}
        items=[self.item(1),self.item(2)]
        def api(path, data=None):
            if path=="search/advanced":
                return {"items":items,"totalNumberOfPages":1,"errors":[]}
            if path=="items/1":
                return {"startDate":(self.NOW-timedelta(minutes=2)).isoformat()}
            raise tradera.TraderaRateLimited("items/{id}", 1800000000)
        with patch("tradera.VINTAGE_SEARCHES", (("pokemon",0),)), \
                patch("tradera.api",side_effect=api), patch("tradera.save"), \
                patch("tradera.seller_feedback",return_value="ok"), patch("tradera.notify") as notify:
            with self.assertRaises(tradera.TraderaRateLimited):
                scan_vintage(state,11.5,self.NOW,{})
            self.assertEqual(state["vintage_last_success"],old)
            self.assertIn("1",state["vintage"])
            self.assertNotIn("2",state["vintage"])
            self.assertEqual(notify.call_count,1)
        _,sent=self.run_scan(state,[items],{1:self.NOW-timedelta(minutes=2),2:self.NOW-timedelta(minutes=3)})
        self.assertEqual(sent,[2])
        self.assertEqual(state["vintage_last_success"],self.NOW.isoformat())

    def test_failed_delivery_does_not_advance(self):
        old=VINTAGE_TRACK_FROM.isoformat()
        state={"vintage_last_success":old}
        with self.assertRaises(RuntimeError):
            self.run_scan(state,[[self.item(1)]],{1:self.NOW-timedelta(minutes=1)},RuntimeError("discord down"))
        self.assertEqual(state["vintage_last_success"],old)

    def test_low_or_missing_seller_feedback_does_not_block(self):
        for feedback in ("50.0% positiv · 2 Bewertungen (12 Monate)", "0 Bewertungen (12 Monate)", "⚠️ Verkäuferbewertungen nicht verfügbar"):
            with self.subTest(feedback=feedback):
                state={}
                _,sent=self.run_scan(state,[[self.item(1)]],{1:self.NOW-timedelta(minutes=1)},feedback=feedback)
                self.assertEqual(sent,[1])

    def test_category_title_and_vintage_sets(self):
        self.assertTrue(eligible(self.item(1,"Mew Goldstar Dragon Frontiers"),"vintage",11.5,self.NOW,True))
        self.assertTrue(eligible(self.item(2,"Pokémonkarte Charizard Crystal Guardians"),"vintage",11.5,self.NOW))
        self.assertFalse(eligible(self.item(3,"Pokemon Skyridge non-holo"),"vintage",11.5,self.NOW))
        self.assertFalse(eligible(self.item(4,"Pokemon Shining Fates"),"vintage",11.5,self.NOW))

class RateLimitTests(unittest.TestCase):
    def test_unknown_429_is_not_retried_aggressively(self):
        error=urllib.error.HTTPError("https://example.test",429,"Too Many Requests",{},None)
        with patch("tradera.urllib.request.urlopen",side_effect=error) as urlopen, patch("tradera.time.sleep") as sleep:
            with self.assertRaises(tradera.RateLimited):
                tradera.request("https://example.test")
            urlopen.assert_called_once()
            sleep.assert_not_called()

    def test_server_retry_after_pauses_only_limited_method(self):
        with patch.dict("os.environ",{"TRADERA_APP_ID":"test","TRADERA_APP_KEY":"test"}), \
                patch("tradera.API_COOLDOWNS",{}), patch("tradera.time.time",return_value=1000), \
                patch("tradera.request",side_effect=[tradera.RateLimited(3600),b"{}"]) as req:
            with self.assertRaises(tradera.TraderaRateLimited):
                tradera.api("items/123")
            self.assertEqual(tradera.API_COOLDOWNS,{"items/{id}":4600})
            with self.assertRaises(tradera.TraderaRateLimited):
                tradera.api("items/456")
            self.assertEqual(req.call_count,1)
            self.assertEqual(tradera.api("search/advanced",{}),{})
            self.assertEqual(req.call_count,2)

    def test_retry_after_numeric(self):
        self.assertEqual(tradera.retry_after_seconds({"Retry-After":"120"}),120)
        self.assertIsNone(tradera.retry_after_seconds({}))

class TargetedVintageTests(unittest.TestCase):
    def test_all_original_gold_stars_english_and_japanese(self):
        self.assertEqual(len(GOLD_STAR_CARDS),27)
        self.assertEqual(sum(len(row[4]) for row in GOLD_STAR_CARDS),30)
        for en, jp, en_number, en_set, jp_variants in GOLD_STAR_CARDS:
            with self.subTest(card=en, number=en_number):
                self.assertTrue(targeted_vintage(f"{en} {en_number}"))
            for jp_number, jp_set in jp_variants:
                with self.subTest(card=en, number=jp_number):
                    self.assertTrue(targeted_vintage(f"{en} {jp_number}"))
                    self.assertTrue(targeted_vintage(f"{jp} {jp_number}"))

    def test_common_listing_formats(self):
        for title in ("Mew ☆", "レックウザ★", "Rayquaza #067 Clash of the Blue Sky",
                      "Rayquaza 67 / 82 JP", "Umbreon 026 PLAY", "Jolteon #027 WCP",
                      "Pikachu 1/2 Gift Box", "Mewtwo 002/002"):
            with self.subTest(title=title):
                self.assertTrue(targeted_vintage(title))

    def test_lugia_aquapolis_without_holo(self):
        for title in ("Lugia Aquapolis", "Lugia 149/147", "Crystal Lugia",
                      "Lugia 090/087", "ルギア 90/87", "Lugia Wind from the Sea"):
            with self.subTest(title=title):
                self.assertTrue(vintage(title))
        for title in ("Lugia 142/103", "Lugia Aquapolis Non Holo", "Lugia V 186/195",
                      "Lugia 149/1470"):
            with self.subTest(title=title):
                self.assertFalse(targeted_vintage(title))

    def test_no_modern_or_unrelated_targeted_cards(self):
        for title in ("Pikachu 1/2", "Pikachu VSTAR 001/002", "Rayquaza VMAX 218/203",
                      "Mewtwo 101/101", "101/101", "Pikachu 104/1100",
                      "Umbreon Gold Star Celebrations", "Greninja Gold Star"):
            with self.subTest(title=title):
                self.assertFalse(targeted_vintage(title))
        self.assertFalse(vintage("Umbreon Gold Star Celebrations"))
        self.assertFalse(vintage("Greninja Gold Star"))

    def test_existing_general_filter_remains(self):
        self.assertTrue(vintage("Pokemon Expedition Holo 2002"))
        self.assertTrue(vintage("Pokemon Arcanine ex Legend Maker"))
        self.assertTrue(vintage("Pokemon Gengar Prime"))
        self.assertTrue(vintage("Pokemon Palkia Lv.X"))
        self.assertFalse(vintage("Pokemon Aquapolis Non Holo"))

class RemovedVintageSetsTests(unittest.TestCase):
    def test_excluded_even_with_date_vintage_or_holo(self):
        for title in ("Pokemon Base Set 1999 Pikachu", "Pokemon Base Set 2 2000",
                      "Pokemon Jungle 1999 Non Holo", "Pokemon Fossil 1999 Holo",
                      "Pokemon Basis-Set 1999", "Pokemon Dschungel 1999",
                      "Pokemon Fossil Vintage PSA 10", "Pokemon Base-Set Holo"):
            with self.subTest(title=title):
                self.assertFalse(vintage(title))
                self.assertFalse(eligible(listing(shortDescription=title), "vintage", 11.5, NOW))

    def test_expedition_base_set_still_requires_holo(self):
        self.assertTrue(vintage("Pokemon Expedition Base Set Holo 2002"))
        self.assertFalse(vintage("Pokemon Expedition Base Set Non Holo 2002"))

    def test_auction_filter_not_changed(self):
        self.assertTrue(eligible(listing(shortDescription="Pokemon Pikachu Jungle 1999 Holo"), "auctions", 11.5, NOW))

class SharedNoiseFilterTests(unittest.TestCase):
    def assert_both(self, title, allowed):
        for mode in ("vintage", "auctions"):
            with self.subTest(title=title, mode=mode):
                self.assertEqual(eligible(listing(shortDescription=title), mode, 11.5, NOW), allowed)

    def test_all_22_whitelisted_species_aliases(self):
        self.assertEqual(len(PRIORITY_POKEMON), 22)
        for aliases in PRIORITY_POKEMON:
            for alias in aliases:
                self.assert_both(f"Pokemon {alias} Vintage 2005 Holo", True)

    def test_unwanted_species_and_generic_titles(self):
        for title in ("Pokemon Arbok Vintage 2004", "Pokemon Arcanine ex Legend Maker",
                      "Pokemon Treecko 2004", "Pokemon Blastoise 1999",
                      "Pokemon Vintage 2005 PSA 10", "Pokemon Mewing Vintage"):
            self.assert_both(title, False)

    def test_original_gold_stars_exempt_in_both_channels(self):
        for en, jp, en_number, en_set, jp_variants in GOLD_STAR_CARDS:
            self.assert_both(f"Pokemon {en} {en_number}", True)
            for jp_number, jp_set in jp_variants:
                self.assert_both(f"Pokemon {jp} {jp_number}", True)
        self.assert_both("Pokemon Regirock Gold Star PSA 8", True)
        self.assert_both("Pokemon Pikachu 001/002 Gift Box", True)
        self.assert_both("Pokemon Mewtwo 2/2 Gift Box", True)
        self.assert_both("Pokemon Arbok Goldstar reprint", False)

    def test_packs_and_boxes_always_filtered(self):
        for title in ("Pokemon Charizard Booster Box 2004", "Pokemon Pikachu Top Trainer Box 2005",
                      "Pokemon Rayquaza Elite Trainer Box 2005", "Pokemon Mew Top-Trainer-Box",
                      "Pokemon Pikachu ETB", "Pokemon Mewtwo boosterbox", "Pokemon Lugia boosterpaket",
                      "Pokemon Pikachu booster låda", "Pokemon Gengar boosterlåda",
                      "Pokemon Charizard Display", "Pokemon Pikachu Tin", "Pokemon Pikachu plåtburk", "Pokemon Charizard Boosterpackung",
                      "Pokemon Pikachu Build & Battle", "Pokemon Gengar Trainer Toolkit",
                      "Pokemon Pikachu Ultra Premium Collection", "Pokemon Pikachu UPC",
                      "Pokemon Umbreon Gold Star booster pack", "Pokemon Jolteon Gold Star sealed boosterbox",
                      "Pokemon Pikachu 001/002 Gift Box unopened", "Pokemon Charizard mystery pack",
                      "Pokemon Charizard 2005 ボックス", "Pokemon Gengar 2005 ブースターパック",
                      "Pokemon Mew Binder", "Pokemon Rayquaza Collection Box"):
            self.assert_both(title, False)

    def test_other_single_card_filters_unchanged(self):
        self.assert_both("Pokemon Charizard 2004 Holo", True)
        self.assert_both("Pokemonkarte Dragoran 2005 PSA 9", True)
        self.assert_both("Pokemon Pikachukort 2005", True)
        self.assert_both("ポケモンカード ピカチュウ 104/110", True)
        self.assert_both("Pokemon Lugia 149/147", True)
        self.assert_both("Pokemon Charizard Box Topper 2002", True)
        self.assert_both("Pokemon Flareon 011/108 World Champions Pack", True)
        self.assertFalse(eligible(listing(shortDescription="Pokemon Rayquaza 2024"), "vintage", 11.5, NOW))
        self.assertTrue(eligible(listing(shortDescription="Pokemon Rayquaza 2024"), "auctions", 11.5, NOW))

class VintageCollectionTests(unittest.TestCase):
    def assert_both(self, title, allowed):
        for mode in ("vintage", "auctions"):
            with self.subTest(title=title, mode=mode):
                self.assertEqual(eligible(listing(shortDescription=title), mode, 11.5, NOW), allowed)

    def test_collection_without_named_pokemon(self):
        for title in ("Gammal Pokémon samling", "Pokémon collection 1999–2007",
                      "Pokémonkort från barndomen", "Pokémon Sammlung EX Era",
                      "Altes Pokémonalbum mit Karten", "Gamla Pokémonkort i pärm",
                      "Äldre Pokémonkortsamling", "Pokemon 2005 bulk lot",
                      "Pokemon vintage binder with cards", "Pokemon 50 gamla kort", "Pokemon gammal samling i pärm", "Pokemon collection 1996",
                      "Pokemon blandad samling Base Set och Neo Genesis",
                      "Pokemon Sammlung 2002 Aquapolis", "Pokemon vintage bundle of cards"):
            with self.subTest(title=title):
                self.assertTrue(vintage_collection(title))
                self.assert_both(title, True)

    def test_sealed_accessories_modern_and_empty(self):
        for title in ("Pokemon Sammlung moderner Karten aus 2025", "Pokemon Pikachu Sammlung 2025",
                      "Pokemon Sammlung", "Pokemon Booster Box Sammlung 1999",
                      "Pokemon vintage sealed collection", "Pokemon vintage album only",
                      "Pokemon altes leeres Album", "Pokemon vintage Tom pärm",
                      "Pokemon vintage binder without cards", "Pokemon vintage binder",
                      "Pokemon gamla album", "Pokemon old album collection", "Pokemon vintage collection 2025", "Pokemon vintage collection boosterpaket",
                      "Pokemon Base Set Sammlung 1999", "Pokemon Fossil collection 1999"):
            self.assert_both(title, False)

    def test_single_card_collection_set_not_treated_as_lot(self):
        self.assertFalse(vintage_collection("Pokemon Charizard Legendary Collection Holo 2002"))
        self.assertTrue(eligible(listing(shortDescription="Pokemon Charizard Legendary Collection Holo 2002"), "vintage", 11.5, NOW))
        self.assertFalse(eligible(listing(shortDescription="Pokemon Arbok Legendary Collection 2002"), "vintage", 11.5, NOW))
        self.assertFalse(eligible(listing(shortDescription="Pokemon Arbok 2004"), "vintage", 11.5, NOW))

    def test_new_collection_no_min_price_auction_threshold_remains(self):
        item=listing(shortDescription="Pokemon gammal samling", maxBid=10, bidCount=0)
        self.assertTrue(eligible(item, "vintage", 11.5, NOW))
        self.assertFalse(eligible(item, "auctions", 11.5, NOW))
        self.assertFalse(eligible(listing(shortDescription="Pokemon gammal samling", bidCount=0), "auctions", 11.5, NOW))

    def test_collection_discord_label(self):
        item=listing(shortDescription="Pokemon gammal samling", categoryId=293307)
        with patch("tradera.request") as request, patch("tradera.time.sleep"), \
                patch.dict("os.environ", {"DISCORD_WEBHOOK_TRADERA_VINTAGE":"https://example.test"}):
            notify(item, "vintage", 11.5, "ok")
        embed=request.call_args.args[1]["embeds"][0]
        self.assertIn("VINTAGE COLLECTION", embed["author"]["name"])

class SellerFeedbackDisplayTests(unittest.TestCase):
    def test_feedback_values_and_missing(self):
        for p,n,expected in [(1,1,"50.0% positiv · 2 Bewertungen (12 Monate)"),
                             (3,0,"100.0% positiv · 3 Bewertungen (12 Monate)"),
                             (0,0,"0 Bewertungen (12 Monate) · keine Bewertungsquote"),
                             (90,10,"90.0% positiv · 100 Bewertungen (12 Monate)")]:
            self.assertEqual(feedback_label({"lastTwelveMonth":{"totalPositive":p,"totalNegative":n}}),expected)
        self.assertIn("nicht verfügbar",feedback_label(None))
        self.assertIn("nicht verfügbar",feedback_label({"lastTwelveMonth":{"totalPositive":-1,"totalNegative":0}}))

    def test_auction_notified_despite_low_feedback(self):
        item=listing(endDate=(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat())
        feedback="50.0% positiv · 2 Bewertungen (12 Monate)"
        with patch.dict("os.environ",{"TRADERA_APP_ID":"test","TRADERA_APP_KEY":"test","DISCORD_WEBHOOK_TRADERA_VINTAGE":"test","DISCORD_WEBHOOK_TRADERA_AUCTIONS":"test"}), \
                patch("tradera.STATE") as state, patch("tradera.fx",return_value=11.5), \
                patch("tradera.search",return_value=[item]), patch("tradera.scan_vintage"), \
                patch("tradera.seller_feedback",return_value=feedback), patch("tradera.save"), \
                patch("tradera.notify") as send:
            state.exists.return_value=False
            main()
        send.assert_called_once_with(item,"auctions",11.5,feedback)

    def test_feedback_displayed_in_both_webhooks(self):
        item=listing(categoryId=293307)
        for mode,env_key in (("vintage","DISCORD_WEBHOOK_TRADERA_VINTAGE"),("auctions","DISCORD_WEBHOOK_TRADERA_AUCTIONS")):
            for feedback in ("50.0% positiv · 2 Bewertungen (12 Monate)","⚠️ Verkäuferbewertungen nicht verfügbar"):
                with patch("tradera.request") as request, patch("tradera.time.sleep"), patch.dict("os.environ",{env_key:"https://example.test"}):
                    notify(item,mode,11.5,feedback)
                fields=request.call_args.args[1]["embeds"][0]["fields"]
                self.assertEqual(next(field["value"] for field in fields if "Verkäufer" in field["name"]),feedback)


class CorocoroMewTests(unittest.TestCase):
    def test_exact_card_and_aliases_without_pokemon_keyword(self):
        for title in ("2001 Shining Mew CoroCoro Holo #151 Neo 4 Japanese",
                      "Coro Coro Mew PSA 9", "Mew Coro-Coro Holo",
                      "Shining Mew #151 Japanese", "Mew 2001 No. 151",
                      "ひかるミュウ コロコロ"):
            with self.subTest(title=title):
                self.assertTrue(corocoro_mew(title))
                self.assertTrue(targeted_vintage(title))
                self.assertTrue(eligible(listing(shortDescription=title), "vintage", 11.5, NOW))
                self.assertTrue(eligible(listing(shortDescription=title), "auctions", 11.5, NOW))

    def test_unrelated_prints_and_noise_remain_excluded_from_target_search(self):
        for title in ("Shining Mew 2017 40/73", "Shining Legends Mew",
                      "Mew 151 2023", "Mewtwo CoroCoro", "ミュウツー コロコロ",
                      "Mew CoroCoro 1996", "Mew CoroCoro Reprint",
                      "Mew CoroCoro non-holo"):
            with self.subTest(title=title):
                self.assertFalse(corocoro_mew(title))
        for mode in ("vintage", "auctions"):
            self.assertFalse(eligible(listing(shortDescription="CoroCoro Mew proxy"), mode, 11.5, NOW))
            self.assertFalse(eligible(listing(shortDescription="CoroCoro Mew booster box"), mode, 11.5, NOW))
        self.assertFalse(eligible(listing(shortDescription="CoroCoro Mew", bidCount=0), "auctions", 11.5, NOW))
        self.assertFalse(eligible(listing(shortDescription="CoroCoro Mew", maxBid=100), "auctions", 11.5, NOW))

    def test_targeted_scan_finds_new_listing_once_and_keeps_cutoff(self):
        now=VINTAGE_TRACK_FROM+timedelta(days=3)
        last=now-timedelta(minutes=15)
        state={"vintage_last_success":last.isoformat()}
        def item(key, title, started):
            return listing(id=key, shortDescription=title, startDate=started.isoformat(),
                           endDate=(now+timedelta(days=1)).isoformat())
        wanted=item(31,"2001 Shining Mew CoroCoro Holo #151 Neo 4 Japanese",now-timedelta(minutes=2))
        old=item(32,"CoroCoro Mew",now-timedelta(days=1))
        other=item(33,"Pokemon Shining Mew 2017 40/73",now-timedelta(minutes=3))
        queries=[]
        def api(path, data=None):
            self.assertEqual(path,"search/advanced")
            query=data["searchWords"]
            queries.append(query)
            items=[wanted,other,old] if query in COROCORO_SEARCH_TERMS else []
            return {"items":items,"totalNumberOfPages":1,"errors":[]}
        with patch("tradera.api",side_effect=api), patch("tradera.save"), \
                patch("tradera.seller_feedback",return_value="ok"), patch("tradera.notify") as notify:
            scan_vintage(state,11.5,now,{})
            self.assertEqual([x.args[0]["id"] for x in notify.call_args_list],[31])
            self.assertTrue(set(COROCORO_SEARCH_TERMS).issubset(queries))
            self.assertEqual(state["vintage_last_success"],now.isoformat())

    def test_auction_target_search_finds_card_once(self):
        now=datetime.now(timezone.utc)
        wanted=listing(id=31,shortDescription="CoroCoro Mew",endDate=(now+timedelta(hours=1)).isoformat())
        unrelated=listing(id=33,shortDescription="Pokemon Shining Mew 2017 40/73",endDate=(now+timedelta(hours=1)).isoformat())
        def search(query,*args):
            return [wanted,unrelated] if query in COROCORO_SEARCH_TERMS else []
        with patch.dict("os.environ",{"TRADERA_APP_ID":"test","TRADERA_APP_KEY":"test","DISCORD_WEBHOOK_TRADERA_VINTAGE":"test","DISCORD_WEBHOOK_TRADERA_AUCTIONS":"test"}), \
                patch("tradera.STATE") as state, patch("tradera.fx",return_value=11.5), \
                patch("tradera.search",side_effect=search), patch("tradera.scan_vintage"), \
                patch("tradera.seller_feedback",return_value="ok"), patch("tradera.save"), \
                patch("tradera.notify") as send:
            state.exists.return_value=False
            main()
        send.assert_called_once_with(wanted,"auctions",11.5,"ok")


class PonchoPikachuTests(unittest.TestCase):
    def test_all_13_original_prints_and_number_variants(self):
        expected={"098/XY-P","150/XY-P","151/XY-P","203/XY-P","204/XY-P",
                  "207/XY-P","208/XY-P","230/XY-P","231/XY-P","274/XY-P",
                  "275/XY-P","037/SM-P","038/SM-P"}
        self.assertEqual({row[0] for row in PONCHO_PIKACHU_CARDS},expected)
        for number in expected:
            for title in (number, f"Pikachu {number} PSA 10",
                          f"ピカチュウ {number}",
                          f"Pikachu {number.replace('/', ' ').replace('-', '')}"):
                with self.subTest(title=title):
                    self.assertTrue(original_poncho_pikachu(title))
                    self.assertTrue(targeted_vintage(title))
                    self.assertTrue(eligible(listing(shortDescription=title),"vintage",11.5,NOW))
                    self.assertTrue(eligible(listing(shortDescription=title),"auctions",11.5,NOW))

    def test_aliases_and_exclusions(self):
        for title in ("Poncho Pikachu Charizard X PSA 10","Pikachu poncho Shiny Rayquaza",
                      "Pretend Magikarp Pikachu","Pretend Gyarados Pikachu","Mega Tokyo's Pikachu","PonchoPikachu",
                      "ポンチョを着たピカチュウ","コイキングごっこピカチュウ","Pikachu Vulpix Poncho"):
            self.assertTrue(original_poncho_pikachu(title),title)
        for title in ("Pikachu 206/XY-P","Pikachu Poncho 206/XY-P","Pikachu 099/XY-P","Pikachu 037/XY-P",
                      "Mario Pikachu 293/XY-P","Pikachu 207/198","Pikachu 2070/XY-P",
                      "Poncho Pikachu reprint","Poncho Pikachu custom fan art",
                      "Pokemon Pikachu Poncho replica","Pokemon Pikachu 207/XY-P replica","Pikachu Poncho Hoodie",
                      "Pokemon Pikachu Poncho 207/XY-P proxy",
                      "Pikachu Poncho 207/XY-P SV-P","Pokemon Pikachu 2025"):
            self.assertFalse(original_poncho_pikachu(title),title)
        for mode in ("vintage","auctions"):
            for title in ("Pikachu Poncho Booster Box 207/XY-P","Pokemon Pikachu Poncho replica",
                          "Pikachu Poncho Hoodie","Pikachu 207/XY-P proxy"):
                self.assertFalse(eligible(listing(shortDescription=title),mode,11.5,NOW),title)
        self.assertFalse(eligible(listing(shortDescription="Pikachu 207/XY-P",bidCount=0),"auctions",11.5,NOW))
        self.assertFalse(eligible(listing(shortDescription="Pikachu 207/XY-P",maxBid=100),"auctions",11.5,NOW))

    def test_targeted_scan_finds_new_listing_once_and_keeps_cutoff(self):
        now=VINTAGE_TRACK_FROM+timedelta(days=3)
        state={"vintage_last_success":(now-timedelta(minutes=15)).isoformat()}
        def item(key, title, started):
            return listing(id=key,shortDescription=title,startDate=started.isoformat(),
                           endDate=(now+timedelta(days=1)).isoformat())
        wanted=item(31,"207/XY-P",now-timedelta(minutes=2))
        old=item(32,"Pikachu 098/XY-P",now-timedelta(days=1))
        other=item(33,"Pokemon Rayquaza 2015 Holo",now-timedelta(minutes=3))
        queries=[]
        def api(path,data=None):
            self.assertEqual(path,"search/advanced")
            query=data["searchWords"]
            queries.append(query)
            items=[wanted,other,old] if query in PONCHO_SEARCH_TERMS else []
            return {"items":items,"totalNumberOfPages":1,"errors":[]}
        with patch("tradera.api",side_effect=api), patch("tradera.save"), \
                patch("tradera.seller_feedback",return_value="ok"), patch("tradera.notify") as notify:
            scan_vintage(state,11.5,now,{})
            self.assertEqual([x.args[0]["id"] for x in notify.call_args_list],[31])
            self.assertTrue(set(PONCHO_SEARCH_TERMS).issubset(queries))
            self.assertEqual(state["vintage_last_success"],now.isoformat())

    def test_auction_target_search_finds_card_once(self):
        now=datetime.now(timezone.utc)
        wanted=listing(id=31,shortDescription="Pretend Magikarp Pikachu",endDate=(now+timedelta(hours=1)).isoformat())
        other=listing(id=33,shortDescription="Pokemon Rayquaza 2015 Holo",endDate=(now+timedelta(hours=1)).isoformat())
        def search(query,*args):
            return [wanted,other] if query in PONCHO_SEARCH_TERMS else []
        with patch.dict("os.environ",{"TRADERA_APP_ID":"test","TRADERA_APP_KEY":"test","DISCORD_WEBHOOK_TRADERA_VINTAGE":"test","DISCORD_WEBHOOK_TRADERA_AUCTIONS":"test"}), \
                patch("tradera.STATE") as state, patch("tradera.fx",return_value=11.5), \
                patch("tradera.search",side_effect=search), patch("tradera.scan_vintage"), \
                patch("tradera.seller_feedback",return_value="ok"), patch("tradera.save"), \
                patch("tradera.notify") as send:
            state.exists.return_value=False
            main()
        send.assert_called_once_with(wanted,"auctions",11.5,"ok")


class ArtPromoTests(unittest.TestCase):
    def assert_both(self, title, expected=True):
        for mode in ("vintage", "auctions"):
            with self.subTest(title=title, mode=mode):
                self.assertEqual(eligible(listing(shortDescription=title), mode, 11.5, NOW), expected)

    def test_all_five_munch_cards(self):
        self.assertEqual([n for n, _ in MUNCH_CARDS], ["286/SM-P","287/SM-P","288/SM-P","289/SM-P","290/SM-P"])
        for number, aliases in MUNCH_CARDS:
            short=number.split("/")[0]
            for title in (number, number.replace("/", " ").replace("-", ""),
                          f"2018 {aliases[0]} #{short} PSA 9", f"Munch #{short} PSA 10",
                          *(f"{alias} Munch" for alias in aliases), f"{aliases[-1]} ムンク"):
                with self.subTest(title=title):
                    self.assertTrue(original_munch(title))
                    self.assertTrue(targeted_vintage(title))
                    self.assert_both(title)
        self.assert_both("Pokemon Munch complete set")
        self.assert_both("Rowlet Scream")
        self.assertTrue(targeted_query_matches("sm-p","290/SM-P"))
        self.assertTrue(targeted_query_matches("sm-p","037/SM-P"))
        self.assertFalse(targeted_query_matches("sm-p","Pikachu 291/SM-P"))

    def test_all_five_masaki_cards(self):
        self.assertEqual([n for n, _ in MASAKI_CARDS], ["065","068","076","094","139"])
        for number, aliases in MASAKI_CARDS:
            for title in (f"{aliases[0]} Masaki", f"Masaki #{number}",
                          f"1999 Japanese Vending Holofoil {aliases[0]} {number} PSA 8",
                          f"{aliases[0]} Communication Evolution Campaign",
                          *(f"{alias} マサキ" for alias in aliases),
                          f"{aliases[-1]} 通信進化キャンペーン"):
                with self.subTest(title=title):
                    self.assertTrue(original_masaki(title))
                    self.assertTrue(targeted_vintage(title))
                    self.assert_both(title)
        self.assert_both("Pokemon Masaki full set 5 cards")

    def test_noise_and_wrong_prints(self):
        for title in ("Pokemon Pikachu Munch 291/SM-P", "Pokemon Munch Pikachu 286/SM-P",
                      "Pokemon Munch Pikachu replica", "Pokemon Munch Eevee poster",
                      "Pokemon Munch Pikachu binder", "Pokemon Munch Rowlet booster box",
                      "Pokemon Pikachu 288/SM-P custom", "Pokemon Munch Pikachu English",
                      "Pokemon Vending Golem 1998 Non-Holo", "Pokemon Alakazam 065",
                      "Pokemon Alakazam 1999", "Pokemon Masaki Gengar 2001 Pokemon Web",
                      "Pokemon Masaki Gengar 5/62 Fossil", "Pokemon Masaki Gengar non-holo",
                      "Pokemon Masaki Alakazam proxy", "Pokemon Masaki Machamp reprint",
                      "Pokemon Masaki Omastar sealed booster box"):
            self.assert_both(title, False)
        self.assertFalse(original_munch("Pikachu 291/SM-P"))
        self.assertFalse(original_masaki("Golem 076"))
        self.assertFalse(original_masaki("Machamp Vending 1998"))
        self.assertFalse(original_masaki("Gengar 094 Pokemon Web"))
        self.assertFalse(targeted_query_matches(PROMO_SEARCH_TERMS[0],"Gengar 094 Pokemon Web"))
        self.assertFalse(targeted_query_matches(PROMO_SEARCH_TERMS[0],"Pokemon Rayquaza 2005 Holo"))

    def test_auction_requirements_unchanged(self):
        for title in ("290/SM-P","Alakazam Masaki"):
            self.assertFalse(eligible(listing(shortDescription=title,bidCount=0),"auctions",11.5,NOW))
            self.assertFalse(eligible(listing(shortDescription=title,maxBid=100),"auctions",11.5,NOW))
            self.assertFalse(eligible(listing(shortDescription=title,endDate=(NOW+timedelta(hours=13)).isoformat()),"auctions",11.5,NOW))

    def test_targeted_scan_deduplicates_and_preserves_cutoff(self):
        now=VINTAGE_TRACK_FROM+timedelta(days=3)
        state={"vintage_last_success":(now-timedelta(minutes=15)).isoformat()}
        def item(key,title,started):
            return listing(id=key,shortDescription=title,startDate=started.isoformat(),
                           endDate=(now+timedelta(days=1)).isoformat())
        wanted=[item(31,"290/SM-P",now-timedelta(minutes=2)),
                item(32,"Masaki Alakazam",now-timedelta(minutes=3))]
        old=item(33,"Masaki Golem",now-timedelta(days=1))
        other=item(34,"Pokemon Munch Eevee replica",now-timedelta(minutes=4))
        queries=[]
        def api(path,data=None):
            self.assertEqual(path,"search/advanced")
            q=data["searchWords"]
            queries.append(q)
            if q in PROMO_SEARCH_TERMS:
                self.assertEqual(data["mode"],"Or")
                items=[*wanted,other,old]
            elif q=="sm-p":
                items=[wanted[0]]
            else:
                items=[]
            return {"items":items,"totalNumberOfPages":1,"errors":[]}
        with patch("tradera.api",side_effect=api), patch("tradera.save"), \
                patch("tradera.seller_feedback",return_value="ok"), patch("tradera.notify") as send:
            scan_vintage(state,11.5,now,{})
            self.assertEqual([x.args[0]["id"] for x in send.call_args_list],[31,32])
            self.assertTrue(set(PROMO_SEARCH_TERMS).issubset(queries))
            self.assertEqual(state["vintage_last_success"],now.isoformat())

    def test_auction_search_and_category_sweep(self):
        now=datetime.now(timezone.utc)
        wanted=[listing(id=31,shortDescription="290/SM-P",endDate=(now+timedelta(hours=1)).isoformat()),
                listing(id=32,shortDescription="Masaki Alakazam",endDate=(now+timedelta(hours=1)).isoformat())]
        other=listing(id=33,shortDescription="Pokemon Munch Pikachu 291/SM-P",endDate=(now+timedelta(hours=1)).isoformat())
        def search(query,*args):
            if query in PROMO_SEARCH_TERMS or not query:
                return [*wanted,other]
            return []
        with patch.dict("os.environ",{"TRADERA_APP_ID":"test","TRADERA_APP_KEY":"test","DISCORD_WEBHOOK_TRADERA_VINTAGE":"test","DISCORD_WEBHOOK_TRADERA_AUCTIONS":"test"}), \
                patch("tradera.STATE") as state, patch("tradera.fx",return_value=11.5), \
                patch("tradera.search",side_effect=search), patch("tradera.scan_vintage"), \
                patch("tradera.seller_feedback",return_value="ok"), patch("tradera.save"), \
                patch("tradera.notify") as send:
            state.exists.return_value=False
            main()
        self.assertEqual([x.args[0]["id"] for x in send.call_args_list],[31,32])

    def test_promo_query_paginates_beyond_old_limit(self):
        first=PROMO_SEARCH_TERMS[0]
        self.assertIn(first,AUCTION_SEARCH_TERMS)
        self.assertIn((first,0),VINTAGE_SEARCHES)
        def api(path,data=None):
            self.assertEqual(data["mode"],"Or")
            return {"items":[listing(id=data["pageNumber"],shortDescription="Munch Rowlet")],
                    "totalNumberOfPages":14,"errors":[]}
        with patch("tradera.api",side_effect=api):
            self.assertEqual(len(list(search(first,"auctions",11.5,NOW,set()))),14)

class FavoriteSetTests(unittest.TestCase):
    def test_exact_catalog_counts_and_all_print_ids(self):
        self.assertEqual(len([s for s in FAVORITE_SETS if s["language"]=="en"]),17)
        counts={"en":0,"ja":0}
        for s in FAVORITE_SETS:
            language="Japanese" if s["language"]=="ja" else "English"
            for c in s["cards"]:
                counts[s["language"]]+=1
                hints=[""]
                if "plain" in c["finish"]: hints.append("Non Holo")
                if "holo" in c["finish"]: hints.append("Holo")
                if "reverse" in c["finish"]: hints.append("Reverse Holo")
                for hint in hints:
                    title=f'{c["name"]} {s["set"]} {c["number"]} {language} {hint}'
                    with self.subTest(title=title):
                        self.assertIs(favorite_set_decision(title),True)
                        self.assertTrue(eligible(listing(shortDescription=title),"vintage",11.5,NOW))
                        self.assertTrue(eligible(listing(shortDescription=title),"auctions",11.5,NOW))
        self.assertEqual(counts,{"en":140,"ja":128})

    def test_number_only_and_aliases(self):
        positives=("Gengar H9/H32 Skyridge","Gengar H9/32","Skyridge H9/H32",
                   "Gengar H09 Skyridge","Mew 19/165","Espeon 102/115",
                   "Rayquaza ex 008/015 Japanese","Japanese Lugia 090/087",
                   "ルギア 090/087","Charizard 089/088 Japanese",
                   "Shining Charizard Japanese","Dark Gengar No.094 Japanese Neo 4",
                   "Mew 55/165 Reverse Holo","Dark Dragonite 15/109 stamped",
                   "Pikachu 86/110 fireworks","Pikachu 74/112 FRLG Reverse",
                   "Dragonite Delta Species 3/113","Charizard Box Topper S1 Legendary Collection",
                   "Celebi ex 006/PLAY","Mew ex 003/015 Mew Lucario Gift Box",
                   "Charizard ex 012/052 Japanese Charizard Starter Deck",
                   "Charizard 032/075 Miracle Crystal Japanese","Pikachu Metal Delta Species Legend Maker 93/92")
        for title in positives:
            with self.subTest(title=title):
                self.assertIs(favorite_set_decision(title),True)
                self.assertTrue(eligible(listing(shortDescription=title),"vintage",11.5,NOW))
        self.assertIsNone(favorite_set_decision("Pikachu 1/2"))

    def test_favorite_non_holos_without_foil_keyword(self):
        positives=("Pokemon Gengar 10/144 Skyridge",
                   "Pokemon Pikachu 86/110 Legendary Collection",
                   "Pokemon Eevee 75/147 Aquapolis", "Pokemon Mew 55/165 Expedition non holo",
                   "Pokemon Dark Dragonite 15/109 Team Rocket Returns",
                   "Pokemon Pikachu 70/111 Neo Genesis", "Pokemon Lugia 20/64 Neo Revelation",
                   "Pokemon Charizard 008/108 World Champions Pack Japanese",
                   "Pokemon Japanese Pikachu 023/108 WCP", "Pokemon Skyridge Gengar 10/144 non-holo",
                   "Pokemon Gengar Skyridge 10/144", "Charizard Expedition", "Pikachu Neo Genesis",
                   "Pikachu 112/PCG-P", "Pikachu 123/PCG-P", "Charizard 054/ADV-P", "Mew 033/P")
        for title in positives:
            for mode in ("vintage","auctions"):
                with self.subTest(title=title,mode=mode):
                    self.assertTrue(eligible(listing(shortDescription=title),mode,11.5,NOW))

    def test_no_unwanted_species_wrong_finish_language_or_fakes(self):
        negatives=("Pokemon Pikachu 70/111 Neo Genesis Holo",
                   "Pokemon Charizard 146/144 Skyridge German",
                   "Pokemon Skyridge Gengar H9/H32 non-holo",
                   "Pokemon Skyridge Arbok 1/144",
                   "Pokemon Skyridge Gengar H9/H32 custom",
                   "Pokemon Skyridge Gengar H9/H32 Booster Box",
                   "Pokemon Charizard ex 012/052 sealed Japanese Charizard Starter Deck",
                   "Pokemon Pikachu Modern Reprint Neo Genesis")
        for title in negatives:
            for mode in ("vintage","auctions"):
                with self.subTest(title=title,mode=mode):
                    self.assertFalse(eligible(listing(shortDescription=title),mode,11.5,NOW))
        self.assertFalse(eligible(listing(shortDescription="Gengar H9/H32",bidCount=0),"auctions",11.5,NOW))
        self.assertFalse(eligible(listing(shortDescription="Gengar H9/H32",maxBid=100),"auctions",11.5,NOW))
        self.assertTrue(eligible(listing(shortDescription="Pokemon vintage Sammlung Skyridge Aquapolis"),"vintage",11.5,NOW))

    def test_targeted_scan_deduplicates_and_preserves_cutoff(self):
        now=VINTAGE_TRACK_FROM+timedelta(days=3)
        state={"vintage_last_success":(now-timedelta(minutes=15)).isoformat()}
        def item(key,title,started):
            return listing(id=key,shortDescription=title,startDate=started.isoformat(),
                           endDate=(now+timedelta(days=1)).isoformat())
        wanted=item(31,"Gengar H9/H32 Skyridge",now-timedelta(minutes=2))
        old=item(32,"Lugia 090/087",now-timedelta(days=1))
        other=item(33,"Pokemon Arbok Skyridge 1/144",now-timedelta(minutes=3))
        queries=[]
        def api(path,data=None):
            self.assertEqual(path,"search/advanced")
            query=data["searchWords"]
            queries.append(query)
            if query in FAVORITE_SEARCH_TERMS:
                self.assertEqual(data["mode"],"Or")
                items=[wanted,other,old]
            else: items=[]
            return {"items":items,"totalNumberOfPages":1,"errors":[]}
        with patch("tradera.api",side_effect=api), patch("tradera.save"), \
                patch("tradera.seller_feedback",return_value="ok"), patch("tradera.notify") as notify:
            scan_vintage(state,11.5,now,{})
            self.assertEqual([x.args[0]["id"] for x in notify.call_args_list],[31])
            self.assertTrue(set(FAVORITE_SEARCH_TERMS).issubset(queries))
            self.assertEqual(state["vintage_last_success"],now.isoformat())

    def test_auction_groups_and_category_sweep_use_dynamic_pages(self):
        first=FAVORITE_SEARCH_TERMS[0]
        def api(path,data=None):
            p=data["pageNumber"]
            self.assertEqual(data["mode"],"Or" if data["searchWords"] else "And")
            self.assertEqual(data["categoryId"],0 if data["searchWords"] else 293307)
            return {"items":[listing(id=p,shortDescription="Skyridge Gengar H9/H32")],
                    "totalNumberOfPages":14,"errors":[]}
        with patch("tradera.api",side_effect=api):
            for query in (first,""):
                self.assertEqual(len(list(search(query,"auctions",11.5,NOW,set()))),14)

    def test_auction_target_search_filters_and_deduplicates(self):
        now=datetime.now(timezone.utc)
        wanted=listing(id=31,shortDescription="Skyridge H9/H32",endDate=(now+timedelta(hours=1)).isoformat())
        other=listing(id=33,shortDescription="Pokemon Arbok Skyridge 1/144",endDate=(now+timedelta(hours=1)).isoformat())
        def search(query,*args):
            return [wanted,other] if query in FAVORITE_SEARCH_TERMS or not query else []
        with patch.dict("os.environ",{"TRADERA_APP_ID":"test","TRADERA_APP_KEY":"test","DISCORD_WEBHOOK_TRADERA_VINTAGE":"test","DISCORD_WEBHOOK_TRADERA_AUCTIONS":"test"}), \
                patch("tradera.STATE") as state, patch("tradera.fx",return_value=11.5), \
                patch("tradera.search",side_effect=search), patch("tradera.scan_vintage"), \
                patch("tradera.seller_feedback",return_value="ok"), patch("tradera.save"), \
                patch("tradera.notify") as send:
            state.exists.return_value=False
            main()
        send.assert_called_once_with(wanted,"auctions",11.5,"ok")

if __name__=="__main__":
    unittest.main()


