import unittest
from rare_promos import rare_promo_decision, PLAY_CARDS, DAISUKI_IDS, SERIES, RARE_PROMO_SEARCH_TERMS
from tradera import eligible_title, targeted_query_matches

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
