import unittest
from rare_promos import rare_promo_decision, PLAY_CARDS, DAISUKI_IDS, SERIES, RARE_PROMO_SEARCH_TERMS
from tradera import eligible_title, targeted_query_matches, targeted_vintage, vintage, vintage_collection

class RarePromoTests(unittest.TestCase):
    def test_all_club_numbers(self):
        for n,name in enumerate(PLAY_CARDS,1):
            title=f"{name} {n:03}/PLAY Japanese"
            self.assertTrue(rare_promo_decision(title),title)
            for mode in ("vintage","auctions"):
                self.assertTrue(eligible_title(title,mode),title)
        for suffix,nums in DAISUKI_IDS.items():
            for n in nums:
                title=f"{n:03}/{suffix} Japanese"
                self.assertTrue(rare_promo_decision(title),title)
                self.assertTrue(eligible_title(title,"vintage"),title)

    def test_every_new_family(self):
        examples=(
            "Fan Club Porygon 700 GET", "Players Club Regice ex", "Daisuki Club Darkrai",
            "Pokemon 2002 McDonalds Charmander", "Charizard e-Series Lottery 2002",
            "Pokemon Art Academy Pikachu 2015", "Pokemon Pal City 2007",
            "ANA Dragonite 1999", "How I Became a Pokemon Card Psyduck",
            "Trade Please", "University Magikarp", "Lucky Stadium", "Mysterious Pearl",
            "Karen's Umbreon VS 2001", "World Champions Pack Swampert",
            "Mew ex Gift Box 003/015", "Movie Anniversary Premium Sheet",
            "POP Series 5 Espeon", "Best of Game Rocket's Scizor Winner",
            "Pikachu W Stamp Jungle", "Poke Card Creator Pack Mudkip",
            "Pokemon Rumble 2009", "Southern Islands Togepi",
            "World Championships Staff Tropical Tidal Wave", "Professor Program promo",
            "Prerelease Clefable 1999", "Nintendo Black Star Promo Kyogre ex 001",
            "Legendary Collection Skyridge Box Topper", "Groudon ex 002 promo 2003",
            "Tropical Present", "Master's Scroll", "Victory Cup 2012",
        )
        for title in examples:
            with self.subTest(title=title):
                self.assertTrue(rare_promo_decision(title))
                self.assertTrue(eligible_title(title,"vintage"))
                self.assertTrue(eligible_title(title,"auctions"))
                self.assertTrue(targeted_query_matches(RARE_PROMO_SEARCH_TERMS[0],title))

    def test_noise_and_wrong_ids(self):
        for title in ("Pokemon Regice 033/PLAY", "Pokemon Daisuki Pikachu 099/L-P",
                      "Pokemon Art Academy Pikachu custom", "Pokemon POP Series 5 Booster",
                      "Pokemon W Stamp Pikachu German", "Pokemon Victory Cup replica",
                      "Pokemon McDonalds 2024 Pikachu", "Pokemon World Championships deck",
                      "Pokemon 2002 McDonalds Pikachu poster", "Pokemon 2025 Play Prize Pack"):
            self.assertIsNot(rare_promo_decision(title),True,title)
        self.assertIsNone(rare_promo_decision("Pokemon Pikachu modern promo"))

    def test_play_of_the_game_and_condition_abbreviations_not_promo_ids(self):
        for title in ("BBD-29 Play of the Game EN EX Foil Magic: The Gathering",
                      "BBD-29 Play of the Game EN EX Foil",
                      "29 Play of the Game Foil", "029 Play", "29 Play the Game",
                      "ABC-019 LP", "019 LP English", "Pokemon Pikachu 19 LP"):
            with self.subTest(title=title):
                self.assertIsNot(rare_promo_decision(title),True)
                self.assertFalse(targeted_vintage(title))
                self.assertFalse(eligible_title(title,"vintage",pokemon_category=True))
        for title in ("029/PLAY", "029-PLAY Japanese", "Rayquaza ex 029 PLAY Japanese",
                      "レックウザ ex 029 PLAY", "Regice ex 001 PLAY PSA 10",
                      "019/L-P Japanese", "044 L-P", "Daisuki Club Raichu 044 LP"):
            with self.subTest(title=title):
                self.assertTrue(rare_promo_decision(title))
                self.assertTrue(eligible_title(title,"vintage"))
                self.assertTrue(eligible_title(title,"auctions"))

    def test_other_franchises_never_bypass_pokemon_filters(self):
        for title in ("BBD-29 Play of the Game EN EX Foil Magic: The Gathering",
                      "MTG 029/PLAY", "Magic the Gathering Gold Star",
                      "Yu-Gi-Oh Gengar Gold Star", "YU GI OH 065 Masaki Gengar",
                      "Disney Lorcana Victory Cup 2012", "Digimon Munch 290/SM-P",
                      "One Piece 019/L-P", "Dragon Ball Super 029/PLAY",
                      "Flesh and Blood Professor Program Promo", "Weiß Schwarz Mysterious Pearl",
                      "Star Wars Unlimited Pokemon vintage collection 1999",
                      "Final Fantasy TCG POP Series 4", "WWE Royal Rumble 2009",
                      "遊戯王 Mew Gold Star"):
            with self.subTest(title=title):
                self.assertIs(rare_promo_decision(title),False)
                self.assertFalse(targeted_vintage(title))
                self.assertFalse(vintage(title))
                self.assertFalse(vintage_collection(title))
                for mode in ("vintage","auctions"):
                    for category in (False,True):
                        self.assertFalse(eligible_title(title,mode,pokemon_category=category))
                self.assertFalse(targeted_query_matches(RARE_PROMO_SEARCH_TERMS[0],title))
