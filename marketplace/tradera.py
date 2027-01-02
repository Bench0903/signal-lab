import os, json, re, math, time, urllib.request, urllib.error, unicodedata
from datetime import datetime, timezone, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
import xml.etree.ElementTree as ET
from functools import lru_cache
from email.utils import parsedate_to_datetime
try:
    from .favorite_cards import FAVORITE_SEARCH_TERMS, favorite_set_decision, favorite_release_reference, LANG_OTHER, LANG_EN, LANG_JA, NON_HOLO
    from .rare_promos import RARE_PROMO_SEARCH_TERMS, rare_promo_decision, rare_release_reference, other_tcg
except ImportError:  # direct script / standalone unittest invocation
    from favorite_cards import FAVORITE_SEARCH_TERMS, favorite_set_decision, favorite_release_reference, LANG_OTHER, LANG_EN, LANG_JA, NON_HOLO
    from rare_promos import RARE_PROMO_SEARCH_TERMS, rare_promo_decision, rare_release_reference, other_tcg

STATE = Path("marketplace/tradera-state.json")
KEYS = ["TRADERA_APP_ID", "TRADERA_APP_KEY", "DISCORD_WEBHOOK_TRADERA_VINTAGE", "DISCORD_WEBHOOK_TRADERA_AUCTIONS"]
AUCTION = {"Auction", "AuctionWithBuyItNow"}
# Reset only the new-listings time window at deployment, not notification IDs.
VINTAGE_TRACK_FROM = datetime(2026, 12, 18, 14, 14, tzinfo=timezone.utc)
VINTAGE_OVERLAP = timedelta(minutes=10)  # search-index delay tolerance
POKEMON = re.compile(r"\bpokemon(?:[- ]?(?:kort(?:en|et)?|kart(?:e|en)|cards?|kort[\s-]*samling(?:en|ar)?|karten[\s-]*sammlung(?:en)?|album(?:s)?|samling(?:en|ar)?|sammlung(?:en)?|collection(?:s)?))?\b|ホケモン")
# Narrow, title-specific searches also find cards listed without "Pokemon".
COROCORO_SEARCH_TERMS = ("mew corocoro", "mew coro coro", "shining mew", "mew 2001", "ミュウ コロコロ")
# All nine official Poncho-wearing Pikachu prints, both Pretend promos and
# the two Mega Tokyo Charizard-poncho prints. Do not include unrelated promos.
PONCHO_PIKACHU_CARDS = (
    ("098/XY-P", "Mega Tokyo (Mega Charizard Y)", 2014),
    ("150/XY-P", "Pretend Magikarp", 2015),
    ("151/XY-P", "Pretend Gyarados", 2015),
    ("203/XY-P", "Mega Audino / Lucario / Slowbro", 2015),
    ("204/XY-P", "Mega Tokyo Creatures Challenge", 2016),
    ("207/XY-P", "Mega Charizard X", 2016),
    ("208/XY-P", "Mega Charizard Y", 2016),
    ("230/XY-P", "Mega Rayquaza", 2016),
    ("231/XY-P", "Shiny Mega Rayquaza", 2016),
    ("274/XY-P", "Mega Gallade / Rayquaza / Ampharos / Mawile", 2016),
    ("275/XY-P", "Mega Lopunny / Diancie / Gardevoir", 2016),
    ("037/SM-P", "Alolan Vulpix", 2017),
    ("038/SM-P", "Vulpix", 2017),
)
PONCHO_SEARCH_TERMS = ("pikachu poncho", "pikachu pretend", "pikachu mega tokyo",
                       "pikachu magikarp", "pikachu gyarados", "ピカチュウ ポンチョ", "ponchopikachu",
                       # Group promo-set searches to avoid 13 separate requests
                       # per channel; exact individual numbers are checked locally.
                       "xy-p", "sm-p")
# A single OR query keeps the added API work small. The existing sm-p
# search also finds Munch card numbers even when sellers omit the series name.
PROMO_SEARCH_TERMS = ("munch masaki scream screaming skriet schrei vending ムンク マサキ 通信進化",)
GROUP_SEARCH_TERMS = (*FAVORITE_SEARCH_TERMS, *PROMO_SEARCH_TERMS, *RARE_PROMO_SEARCH_TERMS)
VINTAGE_SEARCHES = (("", 293307), ("pokemon", 0), ("pokemonkort", 0), ("pokemonkarte", 0),
                    *((term, 293307 if term in RARE_PROMO_SEARCH_TERMS else 0) for term in (*COROCORO_SEARCH_TERMS, *PONCHO_SEARCH_TERMS, *GROUP_SEARCH_TERMS)))
# The category-wide auction sweep catches number/set-only titles as well.
# All new group queries use OR, then exact favorite-card filtering locally.
AUCTION_SEARCH_TERMS = ("pokemon", "pokemonkort", *COROCORO_SEARCH_TERMS, *PONCHO_SEARCH_TERMS,
                        "", *GROUP_SEARCH_TERMS)
VINTAGE = re.compile(r"\b(?:199[89]|200[0-9]|2010|gold[\s-]*star|shining|crystal|lv\.?\s*x|prime|vintage|dragon\s*frontiers|crystal\s*guardians|holon\s*phantoms|delta\s*species|legend\s*maker|unseen\s*forces|power\s*keepers|hidden\s*legends|fire\s*red\s*leaf\s*green|ruby\s*(?:and|&)\s*sapphire|silver\s*border|team\s*rocket|neo\s*(?:genesis|discovery|revelation|destiny)|ex\s*(?:ruby|sandstorm|dragon|hidden|fire|deoxys|emerald|unseen|delta|legend|power|crystal|holon))\b")
def normalize(s):
    return "".join(c for c in unicodedata.normalize("NFKD", s.lower()) if not unicodedata.combining(c))
# Original 2004–2007 Gold Stars: English, Japanese, including PLAY and WCP.
# The same Pokémon can have several Japanese variants; preserve leading zero aliases.
GOLD_STAR_CARDS = (
    ("Mudkip", "ミズゴロウ", "107/109", "Team Rocket Returns", (("033/084", "Rocket Gang Strikes Back"),)),
    ("Torchic", "アチャモ", "108/109", "Team Rocket Returns", (("020/084", "Rocket Gang Strikes Back"),)),
    ("Treecko", "キモリ", "109/109", "Team Rocket Returns", (("011/084", "Rocket Gang Strikes Back"),)),
    ("Latias", "ラティアス", "105/107", "Deoxys", (("065/082", "Clash of the Blue Sky"),)),
    ("Latios", "ラティオス", "106/107", "Deoxys", (("066/082", "Clash of the Blue Sky"),)),
    ("Rayquaza", "レックウザ", "107/107", "Deoxys", (("067/082", "Clash of the Blue Sky"),)),
    ("Entei", "エンテイ", "113/115", "Unseen Forces", (("019/106", "Golden Sky Silvery Ocean"),)),
    ("Raikou", "ライコウ", "114/115", "Unseen Forces", (("039/106", "Golden Sky Silvery Ocean"),)),
    ("Suicune", "スイクン", "115/115", "Unseen Forces", (("032/106", "Golden Sky Silvery Ocean"),)),
    ("Groudon", "グラードン", "111/113", "Delta Species", (("056/086", "Holon Research Tower"),)),
    ("Kyogre", "カイオーガ", "112/113", "Delta Species", (("028/086", "Holon Research Tower"),)),
    ("Metagross", "メタグロス", "113/113", "Delta Species", (("075/086", "Holon Research Tower"),)),
    ("Regice", "レジアイス", "90/92", "Legend Maker", (("033/086", "Mirage Forest"),)),
    ("Regirock", "レジロック", "91/92", "Legend Maker", (("059/086", "Mirage Forest"),)),
    ("Registeel", "レジスチル", "92/92", "Legend Maker", (("076/086", "Mirage Forest"),)),
    ("Gyarados", "ギャラドス", "102/110", "Holon Phantoms", (("008/052", "Holon Phantom"),)),
    ("Mewtwo", "ミュウツー", "103/110", "Holon Phantoms", (("002/002", "Gift Box"),)),
    ("Pikachu", "ピカチュウ", "104/110", "Holon Phantoms", (("001/002", "Gift Box"),)),
    ("Alakazam", "フーディン", "99/100", "Crystal Guardians", (("033/075", "Miracle Crystal"),)),
    ("Celebi", "セレビィ", "100/100", "Crystal Guardians", (("004/075", "Miracle Crystal"),)),
    ("Charizard", "リザードン", "100/101", "Dragon Frontiers", (("052/068", "Offense and Defense of the Furthest Ends"),)),
    ("Mew", "ミュウ", "101/101", "Dragon Frontiers", (("015/068", "Offense and Defense of the Furthest Ends"),)),
    ("Flareon", "ブースター", "100/108", "Power Keepers", (("024/PLAY", "Players Club"), ("011/108", "World Champions Pack"))),
    ("Jolteon", "サンダース", "101/108", "Power Keepers", (("023/PLAY", "Players Club"), ("027/108", "World Champions Pack"))),
    ("Vaporeon", "シャワーズ", "102/108", "Power Keepers", (("022/PLAY", "Players Club"), ("015/108", "World Champions Pack"))),
    ("Espeon", "エーフィ", "16/17", "POP Series 5", (("025/PLAY", "Players Club"),)),
    ("Umbreon", "ブラッキー", "17/17", "POP Series 5", (("026/PLAY", "Players Club"),)),
)

MODERN_REPRINT = re.compile(r"\b(?:celebrations|greninja|vmax|vstar|gx|25th|30th|25\s*anniversary|30\s*anniversary|25\s*jahre|30\s*jahre|sws[h]?\s*144|world\s*championships?\s*(?:deck|replica)|reprint|repro)\b")
EXPLICIT_GOLD_STAR = re.compile(r"\bgold[\s-]*star\b|" + re.escape(normalize("ゴールドスター")))
STAR_SUFFIX = r"\s*(?:[☆★]|\*|\b(?:star|gs)\b|" + re.escape(normalize("スター")) + r")"
LUGIA_NAME = re.compile(r"\blugia\b|" + re.escape(normalize("ルギア")))

def number_pattern(number):
    numerator, denominator = number.lower().split("/")
    left = r"0*" + str(int(numerator))
    right = (r"0*" + str(int(denominator))) if denominator.isdecimal() else re.escape(denominator)
    separator = r"\s*(?:/|-|\bof\b)\s*" if denominator.isdecimal() else r"\s*(?:/|-|\s)\s*"
    return re.compile(r"(?<!\d)" + left + separator + right + r"(?![\w/])")

def name_pattern(en, jp):
    return re.compile(r"(?:\b" + re.escape(normalize(en)) + r"\b|" + re.escape(normalize(jp)) + r")")

def card_rules():
    for en, jp, en_number, en_set, jp_variants in GOLD_STAR_CARDS:
        name = name_pattern(en, jp)
        variants = ((en_number, en_set), *jp_variants)
        compiled = []
        for number, set_name in variants:
            numerator = number.split("/")[0]
            set_expression = re.compile(r"\b" + r"[\s,.-]+".join(map(re.escape, normalize(set_name).split())) + r"\b")
            if set_name == "Players Club":
                set_expression = re.compile(r"\b(?:players?\s*club|play\s*promo)\b")
            elif set_name == "World Champions Pack":
                set_expression = re.compile(r"\b(?:world\s*champions\s*pack|wcp)\b")
            compiled.append((number_pattern(number),
                             re.compile(r"(?<![\w/])0*" + str(int(numerator)) + r"(?![\w/])"),
                             set_expression))
        yield name, re.compile(name.pattern + STAR_SUFFIX), compiled

GOLD_STAR_RULES = tuple(card_rules())
GIFT_BOX_AMBIGUOUS = re.compile(r"(?<!\d)[12]\s*(?:/|-|\bof\b)\s*0*2(?!\d)")
GIFT_BOX_CONTEXT = re.compile(r"\b(?:gift\s*box|2005|lucario)\b")
LUGIA_NUMBERS = (number_pattern("149/147"), number_pattern("090/087"))

def original_gold_star(title):
    """Gold Star exceptions must be independent of the Pokémon whitelist."""
    s = normalize(title)
    if MODERN_REPRINT.search(s):
        return False
    if EXPLICIT_GOLD_STAR.search(s):
        return True
    for name, named_star, variants in GOLD_STAR_RULES:
        if not name.search(s):
            continue
        if named_star.search(s):
            return True
        for full, short, set_name in variants:
            if full.search(s):
                # "Pikachu 1/2" is also used for unrelated cards. Require the
                # printed JP zero-padded number or Gift Box context in that case.
                if (set_name.pattern == r"\bgift[\s,.-]+box\b"
                        and GIFT_BOX_AMBIGUOUS.search(s) and not GIFT_BOX_CONTEXT.search(s)):
                    continue
                return True
            if short.search(s) and set_name.search(s):
                return True
    return False

COROCORO_MEW_NAME = re.compile(r"\bmew(?:[- ]?(?:kort(?:en|et)?|karte(?:n)?|cards?))?\b|" + re.escape(normalize("ミュウ")) + r"(?!ツー)")
COROCORO_NAME = re.compile(r"\bcoro[\s-]*coro\b|" + re.escape(normalize("コロコロ")))
COROCORO_ERA = re.compile(r"\b(?:2001|neo[\s-]*(?:4|iv|destiny))\b")
COROCORO_SHINING = re.compile(r"\b(?:shining|shiny|schillernd(?:es|e)?)\b|" + re.escape(normalize("ひかる")))
COROCORO_NUMBER = re.compile(r"(?<![\d/])151(?![\d/])")
COROCORO_OTHER_PRINT = re.compile(r"\b(?:199[0-9]|2000|200[2-9]|20[1-9][0-9]|shining[\s-]*(?:legends|fates)|non[\s-]*holo|reverse|40\s*/\s*73)\b")

def corocoro_mew(title):
    """Recognize the Japanese 2001 Shining Mew promo, including terse titles."""
    s = normalize(title)
    if not COROCORO_MEW_NAME.search(s) or MODERN_REPRINT.search(s) or COROCORO_OTHER_PRINT.search(s):
        return False
    return bool(COROCORO_NAME.search(s)
                or (COROCORO_SHINING.search(s) and (COROCORO_ERA.search(s) or COROCORO_NUMBER.search(s)))
                or (COROCORO_ERA.search(s) and COROCORO_NUMBER.search(s)))

PONCHO_PIKACHU_NAME = re.compile(r"\bpikachu(?:[- ]?(?:kort(?:en|et)?|karte(?:n)?|cards?))?\b|" + re.escape(normalize("ピカチュウ")))
PONCHO_WORD = re.compile(r"\bponcho(?:s|wearing)?\b|" + re.escape(normalize("ポンチョ")))
PONCHO_COMPOUND = re.compile(r"\b(?:ponchopikachu|pikachuponcho)\b")
PONCHO_OTHER_NUMBER = re.compile(r"(?<![\w/])\d{1,3}\s*(?:/|-)?\s*(?:xy|sm)[\s-]*p(?![\w/])|(?<!\d)\d{1,3}\s*/\s*\d{1,3}(?!\d)")
PONCHO_TOKYO = re.compile(r"\bmega[\s-]*tokyo\b|" + re.escape(normalize("メガトウキョー")))
PONCHO_PRETEND = re.compile(r"\bpretend(?:ing)?\b|" + re.escape(normalize("ごっこ")))
PONCHO_FISH = re.compile(r"\b(?:magikarp|karpador|gyarados|garados)\b|" + "|".join(re.escape(normalize(n)) for n in ("コイキング", "ギャラドス")))
PONCHO_FISH_CONTEXT = re.compile(r"\b(?:2015|japanese|japan|japanisch|jp|jpn|psa|bgs|cgc|promo|graded)\b")
PONCHO_NOISE = re.compile(r"\b(?:proxy|fake|replica|replika|repro(?:duction)?|reprint|custom|fan[\s-]*art|orica|unofficial|metal(?:lic)?|gold[\s-]*plated|digital|online[\s-]*code|rain[\s-]*poncho|regnponcho|hoodie|t[\s-]*shirt|jacka|clothing|klader|mjukisdjur|gosedjur|plush|figur(?:er|ine|ines)|sticker(?:s)?|decal(?:s)?)\b")
PONCHO_MODERN = re.compile(r"\b(?:scarlet[\s-]*(?:and|&)?[\s-]*violet|sv[\s-]*p|s[\s-]*p|swsh|celebrations)\b")

def poncho_number_pattern(number):
    numerator, prefix = number.lower().split("/")
    prefix = prefix.replace("-", r"[\s-]*")
    # Full promo ID, with or without a slash, hyphen, spaces or leading zeros.
    return re.compile(r"(?<![\w/])0*" + str(int(numerator))
                      + r"\s*(?:/|-)?\s*" + prefix + r"(?![\w/])")

PONCHO_NUMBERS = tuple(poncho_number_pattern(n) for n, _, _ in PONCHO_PIKACHU_CARDS)

def original_poncho_pikachu(title):
    """Match exact Japanese promo numbers and established costume names."""
    s = normalize(title)
    if MODERN_REPRINT.search(s) or PONCHO_NOISE.search(s) or PONCHO_MODERN.search(s):
        return False
    if any(n.search(s) for n in PONCHO_NUMBERS):
        return True
    if PONCHO_OTHER_NUMBER.search(s):
        return False
    if PONCHO_COMPOUND.search(s):
        return True
    if not PONCHO_PIKACHU_NAME.search(s):
        return False
    return bool(PONCHO_WORD.search(s) or PONCHO_TOKYO.search(s)
                or (PONCHO_FISH.search(s) and (PONCHO_PRETEND.search(s) or PONCHO_FISH_CONTEXT.search(s))))

# The five original 2018 Munch: A Retrospective SM-P promos.
MUNCH_CARDS = (
    ("286/SM-P", ("Psyduck", "Enton", "コダック")),
    ("287/SM-P", ("Eevee", "Evoli", "イーブイ")),
    ("288/SM-P", ("Pikachu", "ピカチュウ")),
    ("289/SM-P", ("Mimikyu", "Mimigma", "ミミッキュ")),
    ("290/SM-P", ("Rowlet", "Bauz", "モクロー")),
)
# Masaki cards have Pokédex numbers, not unique set/collector numbers.
# Require Masaki/Communication Evolution or an original-era Vending context.
MASAKI_CARDS = (
    ("065", ("Alakazam", "Simsala", "フーディン")),
    ("068", ("Machamp", "Machomei", "カイリキー")),
    ("076", ("Golem", "Geowaz", "ゴローニャ")),
    ("094", ("Gengar", "ゲンガー")),
    ("139", ("Omastar", "Amoroso", "オムスター")),
)
MUNCH_CONTEXT = re.compile(r"\b(?:munch(?:s)?|(?:the\s+)?scream(?:ing)?|skriet|(?:der\s+)?schrei|skr[id]k)\b|" + re.escape(normalize("ムンク")))
MASAKI_CONTEXT = re.compile(r"\b(?:masaki(?:s)?|communication[\s-]*evolution)\b|" + "|".join(re.escape(normalize(n)) for n in ("マサキ", "通信進化")))
VENDING_CONTEXT = re.compile(r"\b(?:vending(?:[\s-]*machine)?|expansion[\s-]*sheet)\b")
MASAKI_HOLO = re.compile(r"\b(?:holo(?:foil|graphic|grafisk)?|foil|glittrig)\b|キラ")
MASAKI_OTHER_PRINT = re.compile(r"\b(?:pokemon[\s-]*web|web[\s-]*(?:series|expansion)|e[\s-]*card|200[0-9]|20[1-9][0-9]|wotc[\s-]*promo|fossil|jungle|base[\s-]*set|expedition|aquapolis|skyridge)\b")
PROMO_SET = re.compile(r"\b(?:complete|full|komplett|hela|helt)[\s-]*(?:set|series|serie|samling|sammlung)\b|\b(?:5|five|fem|funf)[\s-]*(?:cards|kort|karten|promos)\b")
PROMO_EXTRA_NOISE = re.compile(r"\b(?:poster|affisch|art[\s-]*print|painting|canvas|magnet|keychain|nyckelring|acrylic|phone[\s-]*case|mug|tavla)\b")
PROMO_ANY_ID = re.compile(r"(?<![\w/])\d{1,3}\s*(?:/|-)?\s*(?:sm|xy|sv|s)[\s-]*p(?![\w/])|(?<!\d)\d{1,3}\s*/\s*\d{1,3}(?!\d)")
MASAKI_FRACTION = re.compile(r"(?<!\d)\d{1,3}\s*/\s*\d{1,3}(?!\d)")

@lru_cache(maxsize=32)
def series_name_pattern(aliases):
    return re.compile("|".join(priority_name_pattern(alias) for alias in aliases))

def promo_language_ok(s):
    return bool(LANG_JA.search(s) or not (LANG_OTHER.search(s) or LANG_EN.search(s)))

def promo_noise(s):
    return bool(MODERN_REPRINT.search(s) or PONCHO_NOISE.search(s)
                or PONCHO_MODERN.search(s) or PROMO_EXTRA_NOISE.search(s)
                or not promo_language_ok(s))

@lru_cache(maxsize=1)
def munch_number_patterns():
    return tuple((poncho_number_pattern(number), series_name_pattern(aliases),
                  re.compile(r"(?<![\w/])" + number.split("/")[0] + r"(?![\w/])"))
                 for number, aliases in MUNCH_CARDS)

def original_munch(title):
    s = normalize(title)
    if promo_noise(s):
        return False
    rules = munch_number_patterns()
    names = [name for _, name, _ in rules if name.search(s)]
    ids = [(name, short) for full, name, short in rules if full.search(s)]
    if ids:
        return not names or any(name.search(s) for name, _ in ids)
    if PROMO_ANY_ID.search(s):
        return False
    if MUNCH_CONTEXT.search(s):
        return bool(names or PROMO_SET.search(s) or any(short.search(s) for _, _, short in rules))
    # PSA-style titles can omit the series and /SM-P suffix.
    return bool(re.search(r"\b2018\b", s) and any(name.search(s) and short.search(s) for _, name, short in rules))

def original_masaki(title):
    s = normalize(title)
    if promo_noise(s) or MASAKI_OTHER_PRINT.search(s) or NON_HOLO.search(s) or MASAKI_FRACTION.search(s):
        return False
    named = any(series_name_pattern(aliases).search(s) for _, aliases in MASAKI_CARDS)
    if MASAKI_CONTEXT.search(s):
        return bool(named or PROMO_SET.search(s) or any(re.search(r"(?<![\w/])0*" + str(int(number)) + r"(?![\w/])", s) for number, _ in MASAKI_CARDS))
    # Number or name alone cannot identify Masaki; other cards share the same Pokédex number.
    return bool(named and VENDING_CONTEXT.search(s) and (re.search(r"\b1999\b", s) or MASAKI_HOLO.search(s)))

def original_art_promos(title):
    return original_munch(title) or original_masaki(title)

def art_promo_hint(title):
    """Stop explicit but invalid series claims from falling through the general auction filter."""
    s = normalize(title)
    return bool(MASAKI_CONTEXT.search(s) or MUNCH_CONTEXT.search(s)
                or any(full.search(s) for full, _, _ in munch_number_patterns()))

def targeted_query_matches(query, title):
    if other_tcg(title): return False
    if query in COROCORO_SEARCH_TERMS:
        return corocoro_mew(title)
    if query in PONCHO_SEARCH_TERMS:
        return original_poncho_pikachu(title) or (query == "sm-p" and original_munch(title))
    if query in RARE_PROMO_SEARCH_TERMS:
        return rare_promo_decision(title) is True
    if query in PROMO_SEARCH_TERMS:
        return original_art_promos(title)
    if query in FAVORITE_SEARCH_TERMS:
        return favorite_set_decision(title) is True or rare_promo_decision(title) is True
    return True

def targeted_vintage(title):
    """Match original grails even when sellers omit Gold Star, holo or vintage."""
    s = normalize(title)
    if other_tcg(s): return False
    if MODERN_REPRINT.search(s):
        return False
    if corocoro_mew(s) or original_poncho_pikachu(s) or original_art_promos(s) or favorite_set_decision(s) is True or rare_promo_decision(s) is True:
        return True
    if LUGIA_NAME.search(s):
        if not re.search(r"\b(?:non[ -]?holo|reverse)\b", s):
            if (re.search(r"\b(?:aquapolis|crystal|wind\s+from\s+the\s+sea)\b", s)
                    or normalize("海からの風") in s or any(n.search(s) for n in LUGIA_NUMBERS)):
                return True
    return original_gold_star(s)

# Names on the user-approved whitelist. Swedish listings usually use English names.
# Keep the original German/English names and common Japanese/French spellings.
PRIORITY_POKEMON = (
    ("Glurak", "Charizard", "リザードン", "Dracaufeu"),
    ("Pikachu", "ピカチュウ"),
    ("Gengar", "ゲンガー", "Ectoplasma"),
    ("Rayquaza", "レックウザ"),
    ("Nachtara", "Umbreon", "ブラッキー", "Noctali"),
    ("Mew", "ミュウ"),
    ("Mewtu", "Mewtwo", "ミュウツー"),
    ("Lugia", "ルギア"),
    ("Dragoran", "Dragonite", "カイリュー", "Dracolosse"),
    ("Garados", "Gyarados", "ギャラドス", "Léviator"),
    ("Evoli", "Eevee", "イーブイ", "Évoli"),
    ("Latias", "ラティアス"),
    ("Latios", "ラティオス"),
    ("Mimigma", "Mimikyu", "ミミッキュ", "Mimiqui"),
    ("Ho-Oh", "Ho Oh", "HoOh", "ホウオウ"),
    ("Despotar", "Tyranitar", "バンギラス", "Tyranocif"),
    ("Giratina", "ギラティナ"),
    ("Celebi", "セレビィ"),
    ("Enton", "Psyduck", "コダック", "Psykokwak"),
    ("Karpador", "Magikarp", "コイキング", "Magicarpe"),
    ("Psiana", "Espeon", "エーフィ", "Mentali"),
    ("Relaxo", "Snorlax", "カビゴン", "Ronflex"),
)

# Latin names need word boundaries (no matching an arbitrary substring). A
# concatenated card word, commonly seen in Swedish/German titles, is allowed.
def priority_name_pattern(alias):
    name = normalize(alias)
    if name.isascii():
        if name in ("ho-oh", "ho oh", "hooh"):
            name = r"ho[\s-]*oh"
        else:
            name = re.escape(name)
        return r"\b" + name + r"(?:[- ]?(?:kort(?:en|et)?|kart(?:e|en)|cards?))?\b"
    return re.escape(name)

PRIORITY_NAME = re.compile("|".join(
    priority_name_pattern(alias) for species in PRIORITY_POKEMON for alias in species
))

# Exclude packaging, sealed-product types and accessories in BOTH modes.
PRODUCT_NOISE = re.compile(
    r"\b(?:boosters?(?:[\s-]*(?:box(?:es|en|ar)?|packs?|packung(?:en)?|paket(?:en|et)?|bundles?|displays?|cases?|lada(?:n|or)?))?"
    r"|display(?:s|box(?:es)?|lada(?:n|or)?)?|(?:elite|top)[\s-]*trainer(?:[\s-]*box(?:es|en|ar)?)?"
    r"|trainer[\s-]*box(?:es|en|ar)?|etbs?|ttbs?|upc|ultra[\s-]*premium[\s-]*collection"
    r"|premium[\s-]*collection|collection[\s-]*box(?:es|en|ar)?|box(?:es|en|ar)?"
    r"|bundles?|tins?(?:[\s-]*box(?:es|en|ar)?)?|stal[\s-]*box(?:en|ar)?|plat[\s-]*burk(?:en|ar)?"
    r"|blisters?(?:[\s-]*packs?)?|(?:theme|battle|starter|structure)[\s-]*decks?|build[\s-]*(?:and|&)[\s-]*battle|battle[\s-]*academy|trainer[\s-]*toolkit"
    r"|(?:sealed|display)[\s-]*case(?:s)?|(?:sleeved|jumbo|fun|triple|mystery)[\s-]*packs?"
    r"|binder(?:s)?|album(?:s)?|parm(?:en|ar)?|play[\s-]*mats?|sleeves?|figur(?:er|en|es|ine|ines)?|plush(?:ies)?"
    r"|game[\s-]*boy|gba|nintendo)\b"
    r"|" + "|".join(re.escape(normalize(x)) for x in ("ボックス", "ブースターパック", "トレーナーボックス"))
)
SEALED_HINT = re.compile(r"\b(?:sealed|unopened|factory[\s-]*sealed|versiegelt|ungeoffnet|ooppnad(?:e|t)?|obruten|inplastad|ovp)\b|" + re.escape(normalize("未開封")))
GIFT_BOX_PHRASE = re.compile(r"\bgift[\s-]*box\b")
BOX_TOPPER_PHRASE = re.compile(r"\bbox[\s-]*topper\b")
GIFT_BOX_CARD_NUMBER = (number_pattern("001/002"), number_pattern("002/002"))
GIFT_BOX_CARD_PROOF = re.compile(r"\b(?:psa|bgs|cgc|holo|card|karte|kort|graded)\b")

def product_noise(title, is_gold_star=False, is_collection=False, is_favorite=False):
    # A card can legitimately name its original release (JP 2005 Gift Box).
    # Do not bypass the exclusion for an unopened whole box.
    s = BOX_TOPPER_PHRASE.sub("card", title)
    if (is_gold_star and GIFT_BOX_PHRASE.search(s) and not SEALED_HINT.search(s)
            and (name_pattern("Pikachu", "ピカチュウ").search(s) or name_pattern("Mewtwo", "ミュウツー").search(s)
                 or re.search(r"\bmewtu\b", s))
            and (any(n.search(s) for n in GIFT_BOX_CARD_NUMBER) or GIFT_BOX_CARD_PROOF.search(s))):
        s = GIFT_BOX_PHRASE.sub("gift card release", s)
    if is_favorite and not SEALED_HINT.search(s) and favorite_release_reference(s):
        # A verified Japanese single card may legitimately name its original
        # starter deck or gift-box release. Never exempt sealed/full products.
        if not re.search(r"\b(?:complete|full|entire|komplett|hela|helt)\s+(?:deck|box)\b", s):
            s = re.sub(r"\b(?:gift[\s-]*box|(?:constructed[\s-]*)?starter[\s-]*decks?|quarter[\s-]*decks?|standard[\s-]*decks?)\b", "card release", s)
    if is_collection:
        # A confirmed vintage lot can be stored in an album or binder, or sold as a card bundle.
        s = COLLECTION_BINDER_NOISE.sub("card contents", s)
        s = COLLECTION_BUNDLE.sub("card lot", s)
    return bool(PRODUCT_NOISE.search(s))

EXCLUDED_VINTAGE_SETS = re.compile(r"\b(?:base[\s-]*set|basis[\s-]*set|grund[\s-]*set|bas[\s-]*set|jungle|dschungel|fossil)\b")
EXPEDITION_BASE_SET = re.compile(r"\bexpedition[\s-]+base[\s-]*set\b")

# Separate exception for vintage card lots. No individual Pokémon needs to be named.
# Do NOT treat a set named "... Collection" as a card lot.
SINGLE_CARD_COLLECTION_SET = re.compile(r"\b(?:legendary|classic|southern[\s-]*islands)[\s-]*collection\b")
COLLECTION_WORDS = re.compile(
    r"\b(?:pokemon[\s-]*)?(?:(?:kort|karten|card)[\s-]*)?"
    r"(?:samling(?:en|ar)?|sammlung(?:en)?|sammlungsauflosung|sammlungsverkauf|collection(?:s)?|lot(?:s)?|parti(?:et|er)?|konvolut(?:e)?|bulk|bundle(?:s)?|kortpaket(?:et)?)\b"
)
COLLECTION_ALBUM = re.compile(
    r"\b(?:pokemon[\s-]*)?(?:(?:samlar|sammel|card|karten)[\s-]*)?"
    r"(?:album(?:s|et)?|binder(?:s)?|ordner(?:n)?|parm(?:en|ar)?)\b"
)
CARDS_IN_ALBUM = re.compile(
    r"\b(?:mit[\s-]+(?:pokemon[\s-]*)?karten|with[\s-]+(?:pokemon[\s-]*)?cards|med[\s-]+(?:pokemon[\s-]*)?kort"
    r"|inklusive[\s-]+(?:pokemon[\s-]*)?(?:karten|kort)|(?:including|includes)[\s-]+cards|fylld(?:a|t)?|full[\s-]+of[\s-]+cards|gefullt(?:er|e|es)?"
    r"|(?:pokemon[\s-]*)?kort[\s-]+i[\s-]+(?:parm|album)|karten[\s-]+im[\s-]+(?:album|ordner)|cards[\s-]+in[\s-]+(?:a[\s-]+)?(?:binder|album)|samling(?:en)?[\s-]+i[\s-]+(?:parm|album)|sammlung[\s-]+im[\s-]+(?:ordner|album)|collection[\s-]+in[\s-]+(?:a[\s-]+)?(?:binder|album))\b"
)
COUNTED_CARDS = re.compile(r"\b(?:[2-9]|[1-9][0-9]{1,4})\s*(?:(?:gamla|aldre|old|vintage|alte|altere)\s+)?(?:kort|karten|cards|cartes|st(?:ycken)?)\b")
CHILDHOOD = re.compile(r"\b(?:kindheit|barndom(?:en|sminnen)?|childhood|enfance|fran[\s-]+nar[\s-]+jag[\s-]+var[\s-]+liten)\b")
OLD_CARD_WORDS = re.compile(r"\b(?:pokemon[\s-]*)?(?:kort(?:en|et)?|karten|cards|cartes)\b")
EMPTY_COLLECTION = re.compile(
    r"\b(?:leer(?:e|er|es|en)?|empt(?:y|ied)|tom(?:ma|t)?|utan[\s-]+kort|ohne[\s-]+karten|no[\s-]+cards|without[\s-]+cards"
    r"|(?:only|bare)[\s-]+(?:an?[\s-]+)?(?:album|binder|parm)|(?:album|binder|parm)[\s-]+only)\b"
)
COLLECTION_AGE = re.compile(
    r"\b(?:vintage|retro|wotc|old(?:er)?|gammal|gamla|aldre|alt(?:e|er|es|en)?|alter(?:e|er|es|en)?"
    r"|antique|ancien(?:ne|nes|s)?|90[\s-]*(?:tal(?:et)?|s|er)|00[\s-]*(?:tal(?:et)?|s|er)|nineties|zweitausender)\b"
)
COLLECTION_YEARS = re.compile(r"\b(?:199[6-9]|200[0-9]|2010)\b")
MODERN_COLLECTION_YEAR = re.compile(r"\b(?:201[1-9]|202[0-9])\b")
COLLECTION_SETS = re.compile(
    r"\b(?:ex[\s-]*(?:era|zeit|ruby|sandstorm|dragon|hidden|fire|deoxys|emerald|unseen|delta|legend|power|crystal|holon)"
    r"|silver[\s-]*border|neo(?:[\s-]*(?:genesis|discovery|revelation|destiny))?|team[\s-]*rocket(?:[\s-]*returns)?"
    r"|e[\s-]*series|expedition|aquapolis|skyridge|dragon[\s-]*frontiers|crystal[\s-]*guardians|holon[\s-]*phantoms|delta[\s-]*species"
    r"|legend[\s-]*maker|unseen[\s-]*forces|power[\s-]*keepers|hidden[\s-]*legends|heart[\s-]*gold|soul[\s-]*silver|lv\.?[\s-]*x|prime)\b"
)
MIXED_COLLECTION = re.compile(r"\b(?:mixed|gemischt(?:e|er|es|en)?|blandad(?:e|t)?|blandat|diverse|verschiedene|various|olika)\b")
MODERN_COLLECTION = re.compile(r"\b(?:modern(?:e|a|er|es|en)?|nyare|scarlet[\s-]*(?:and|&)?[\s-]*violet|shining[\s-]*fates|destined[\s-]*rivals|journey[\s-]*together|celebrations)\b")
COLLECTION_BINDER_NOISE = re.compile(r"\b(?:binder(?:s)?|album(?:s|et)?|parm(?:en|ar)?|ordner(?:n)?)\b")
COLLECTION_BUNDLE = re.compile(r"\bbundles?\b")

def collection_intent(title):
    s = SINGLE_CARD_COLLECTION_SET.sub("set", normalize(title))
    return bool(COLLECTION_WORDS.search(s) or COLLECTION_ALBUM.search(s)
                or COUNTED_CARDS.search(s) or (CHILDHOOD.search(s) and OLD_CARD_WORDS.search(s)))

def vintage_collection(title):
    s = normalize(title)
    if other_tcg(s): return False
    if not collection_intent(s) or EMPTY_COLLECTION.search(s) or SEALED_HINT.search(s):
        return False
    # A binder/album itself is not a collection; look for actual cards in it.
    if COLLECTION_ALBUM.search(s) and not (CARDS_IN_ALBUM.search(s) or COUNTED_CARDS.search(s)):
        return False
    strong = bool(COLLECTION_YEARS.search(s) or COLLECTION_SETS.search(s) or original_gold_star(s))
    if (MODERN_COLLECTION.search(s) or MODERN_COLLECTION_YEAR.search(s)) and not strong and not CHILDHOOD.search(s):
        return False
    # Preserve the previous Base/Jungle/Fossil exclusion for explicitly
    # limited collections of those sets, but allow genuinely mixed vintage lots.
    if EXCLUDED_VINTAGE_SETS.search(EXPEDITION_BASE_SET.sub("expedition", s)):
        if not (COLLECTION_SETS.search(s) or MIXED_COLLECTION.search(s) or original_gold_star(s)):
            return False
    return bool(strong or COLLECTION_AGE.search(s) or CHILDHOOD.search(s))

def vintage(title):
    s = normalize(title)
    rare = rare_promo_decision(s)
    if rare is not None:
        return rare
    # Expedition's official name is Expedition Base Set, not the original Base Set.
    if EXCLUDED_VINTAGE_SETS.search(EXPEDITION_BASE_SET.sub("expedition", s)):
        return False
    if EXPLICIT_GOLD_STAR.search(s) and MODERN_REPRINT.search(s):
        return False
    # Independently requested grails must remain active even when their titles
    # refer to a neighboring set (e.g. CoroCoro Mew advertised as Neo 4).
    if corocoro_mew(s) or original_poncho_pikachu(s) or original_gold_star(s) or original_art_promos(s):
        return True
    favorite = favorite_set_decision(s)
    if favorite is not None:
        return favorite
    if targeted_vintage(s):
        return True
    if re.search(r"\b(expedition|aquapolis|skyridge)\b", s):
        return bool(re.search(r"\bholo\b", s)) and not re.search(r"\bnon[ -]?holo\b|\breverse\b", s)
    return bool(VINTAGE.search(s))
# A 429 is a service limit, not a malformed listing. Never retry aggressively.
API_COOLDOWNS = {}
DEFAULT_RATE_LIMIT_PAUSE = 30 * 60  # seconds; Retry-After takes precedence

class RateLimited(RuntimeError):
    def __init__(self, retry_after=None):
        super().__init__("HTTP 429")
        self.retry_after = retry_after

class TraderaRateLimited(RuntimeError):
    def __init__(self, method, until):
        super().__init__(f"Tradera {method}: HTTP 429; next attempt after "
                         f"{datetime.fromtimestamp(until, timezone.utc).isoformat()}")
        self.method = method
        self.until = until

def retry_after_seconds(headers):
    raw = headers.get("Retry-After") if headers else None
    if not raw:
        return None
    try:
        seconds = float(raw)
        if math.isfinite(seconds):
            return max(0, seconds)
    except ValueError:
        try:
            return max(0, parsedate_to_datetime(raw).timestamp() - time.time())
        except (ValueError, TypeError, OverflowError):
            pass
    return None

def request(url, data=None, headers=None):
    h = {"User-Agent":"PokemonMarketplaceMonitor/1.0", **(headers or {})}
    if data is not None:
        h["Content-Type"]="application/json"
    req=urllib.request.Request(url, data=None if data is None else json.dumps(data).encode(), headers=h)
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as res:
                raw=res.read()
                return raw
        except urllib.error.HTTPError as e:
            if e.code == 429:
                delay = retry_after_seconds(e.headers)
                if delay is not None and delay <= 10 and attempt < 2:
                    time.sleep(max(1, delay))
                    continue
                raise RateLimited(delay) from None
            if e.code not in (500,502,503,504) or attempt==2:
                raise RuntimeError(f"HTTP {e.code}") from None
            time.sleep(2**attempt)
        except (OSError, TimeoutError):
            if attempt==2: raise RuntimeError("Network request failed") from None
            time.sleep(2**attempt)
def check_api_cooldown(method):
    until = API_COOLDOWNS.get(method, 0)
    if until > time.time():
        raise TraderaRateLimited(method, until)
    API_COOLDOWNS.pop(method, None)

def api(path, data=None):
    # Quotas are per API method, not per listing or per seller ID.
    method = re.sub(r"(?<=/)\d+(?=/|$)", "{id}", path)
    check_api_cooldown(method)
    try:
        return json.loads(request("https://api.tradera.com/v4/"+path,data,{"X-App-Id":os.environ[KEYS[0]],"X-App-Key":os.environ[KEYS[1]]}))
    except RateLimited as exc:
        # Without a server-specified time, allow capacity to recover before retrying.
        delay = exc.retry_after if exc.retry_after is not None else DEFAULT_RATE_LIMIT_PAUSE
        until = time.time() + max(60, delay)
        API_COOLDOWNS[method] = until
        raise TraderaRateLimited(method, until) from None
def fx():
    root=ET.fromstring(request("https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"))
    return next(float(e.attrib["rate"]) for e in root.iter() if e.attrib.get("currency")=="SEK")
def end(item):
    return datetime.fromisoformat(item["endDate"].replace("Z","+00:00"))
def search(query, mode, rate, now, previously_scanned):
    params={"searchWords":query,"categoryId":293307 if not query else 0,
            "mode":"Or" if query in GROUP_SEARCH_TERMS else "And",
            "itemStatus":"Active","itemType":"All","orderBy":"StartDateDescending","itemsPerPage":240}
    if mode=="auctions":
        params.update(itemType="Auction",orderBy="EndDateAscending",priceMinimum=math.ceil(50*rate),bidsMinimum=1)
    exhaustive = mode=="auctions" and (not query or query in GROUP_SEARCH_TERMS or query == "sm-p")
    page=1
    visited=set()
    while True:
        result=api("search/advanced",{**params,"pageNumber":page})
        if result.get("errors"): raise RuntimeError("Tradera search returned errors")
        items=result.get("items") or []
        if not items: return
        signature=tuple(str(x["id"]) for x in items)
        if signature in visited:
            raise RuntimeError("Tradera repeated an auction/search page")
        visited.add(signature)
        # Bid and threshold checks execute even when IDs have been scanned before.
        already_scanned = all(str(x["id"]) in previously_scanned for x in items)
        for item in items:
            if mode=="auctions" and end(item)>now+timedelta(hours=12): return
            yield item
        if already_scanned and mode=="vintage": return
        if page>=result["totalNumberOfPages"]: return
        if page>=12 and not exhaustive:
            print("WARNING: page cap reached", mode, query)
            return
        page+=1
def listing_start(item, cache):
    """SearchItem has no startDate in v4; fetch the actual item when needed."""
    key = str(item["id"])
    if key not in cache:
        try:
            detail = item if item.get("startDate") else api(f"items/{int(key)}")
        except RuntimeError as exc:
            if str(exc) == "HTTP 404":  # removed between search and detail lookup
                cache[key] = None
                return None
            raise
        try:
            started = datetime.fromisoformat(detail["startDate"].replace("Z", "+00:00"))
        except (KeyError, ValueError, TypeError, AttributeError) as exc:
            raise RuntimeError(f"Tradera missing/invalid startDate for item {key}") from exc
        if started.tzinfo is None:
            started = started.replace(tzinfo=ZoneInfo("Europe/Stockholm"))
        cache[key] = started
    return cache[key]

def vintage_cutoff(state):
    last = state.get("vintage_last_success")
    return max(VINTAGE_TRACK_FROM, datetime.fromisoformat(last)-VINTAGE_OVERLAP) if last else VINTAGE_TRACK_FROM

def eligible_title(title, mode, pokemon_category=False):
    """Shared title policy for Tradera and eBay (platform-independent)."""
    title=normalize(title or "")
    if other_tcg(title): return False
    is_corocoro_mew = corocoro_mew(title)
    is_poncho = original_poncho_pikachu(title)
    rare = rare_promo_decision(title)
    if rare is False: return False
    is_art_promo = original_art_promos(title) or rare is True
    if not is_art_promo and art_promo_hint(title): return False
    favorite = favorite_set_decision(title)
    is_favorite = favorite is True
    if not pokemon_category and not is_corocoro_mew and not is_poncho and not is_art_promo and not is_favorite and not POKEMON.search(title): return False
    # Explicitly reject fake/modern Poncho offers even in general searches.
    if not is_poncho and (PONCHO_COMPOUND.search(title)
            or (PONCHO_PIKACHU_NAME.search(title) and PONCHO_WORD.search(title))
            or any(n.search(title) for n in PONCHO_NUMBERS)): return False
    if re.search(r"\b(?:proxy|fake|replika|digital|online code)\b",title): return False
    is_gold_star = original_gold_star(title)
    is_collection = vintage_collection(title)
    # Product exclusions always win, even when a wanted Pokémon is printed on the box.
    if favorite is False and not is_collection and not is_gold_star and not is_poncho and not is_art_promo and not is_corocoro_mew: return False
    if product_noise(rare_release_reference(title) if rare is True else title, is_gold_star, is_collection, is_favorite): return False
    if collection_intent(title) and not is_collection and not is_gold_star and not is_poncho and not is_art_promo and not is_favorite: return False
    if not is_collection and not is_gold_star and not is_corocoro_mew and not is_poncho and not is_art_promo and not is_favorite and not PRIORITY_NAME.search(title): return False
    if mode=="vintage":
        if is_collection: return True
        if re.search(r"\b(?:shining\s*fates|shining\s*legends|destined\s*rivals|journey\s*together)\b", title):
            return False
        return vintage(title)
    return True

def eligible(item, mode, rate, now, pokemon_category=False):
    if item.get("isEnded") or end(item)<=now: return False
    if not eligible_title(item.get("shortDescription") or "", mode, pokemon_category): return False
    if mode=="vintage": return True
    return (item.get("itemType") in AUCTION and (item.get("bidCount") or 0)>=1
            and (item.get("maxBid") or 0)>=50*rate and end(item)<=now+timedelta(hours=12))

def scan_vintage(state, rate, now, seller_cache):
    cutoff = vintage_cutoff(state)
    seen = state.setdefault("vintage", {})
    starts, checked = {}, set()
    pages = scanned = candidates = too_old = sent = 0
    print(f"vintage scan window {cutoff.isoformat()} -> {now.isoformat()}", flush=True)
    for query, category in VINTAGE_SEARCHES:
        params = dict(searchWords=query, categoryId=category, mode="Or" if query in GROUP_SEARCH_TERMS else "And",
                      itemStatus="Active", itemType="All", orderBy="StartDateDescending",
                      itemsPerPage=240)
        page = 1
        visited = set()
        while True:
            result = api("search/advanced", {**params, "pageNumber":page})
            if result.get("errors"):
                raise RuntimeError(f"Tradera vintage search error: category={category} query={query!r}")
            items = result.get("items") or []
            if not items:
                break
            signature = tuple(str(item["id"]) for item in items)
            if signature in visited:
                raise RuntimeError("Tradera repeated a search page; vintage cursor not advanced")
            visited.add(signature)
            pages += 1
            scanned += len(items)
            reached_cutoff = False
            for item in items:
                key = str(item["id"])
                if starts.get(key) is not None and starts[key] < cutoff:
                    reached_cutoff = True
                    break
                if key in seen or key in checked:
                    continue
                if not targeted_query_matches(query, item.get("shortDescription") or ""):
                    continue
                if not eligible(item,"vintage",rate,now,pokemon_category=bool(category)):
                    continue
                checked.add(key)
                candidates += 1
                started = listing_start(item, starts)
                if started is None:
                    continue
                if started < cutoff:
                    # StartDateDescending: all subsequent results in this search
                    # are older. Do not fetch each of their detail records.
                    too_old += 1
                    reached_cutoff = True
                    break
                if started > now:
                    continue
                feedback = seller_feedback(item,seller_cache)
                notify({**item,"startDate":started.isoformat()}, "vintage", rate, feedback)
                seen[key] = end(item).isoformat()
                save(state)  # retain Discord delivery IDs even if later requests fail
                sent += 1
            if reached_cutoff or page >= result["totalNumberOfPages"]:
                break
            # When no matching candidate crossed the cutoff, check the page
            # boundary before fetching the next page (also works on nonmatches).
            oldest = next((stamp for item in reversed(items)
                           if (stamp := listing_start(item, starts)) is not None), None)
            if oldest is not None and oldest < cutoff:
                break
            page += 1
    # Advance only after every search and every Discord delivery succeeded.
    state["vintage_last_success"] = now.isoformat()
    state.pop("scanned_vintage", None)  # legacy full inventory cache no longer used
    save(state)
    print(f"vintage notified {sent}; pages={pages} results={scanned} candidates={candidates} outside_window={too_old} detail_lookups={len(starts)}", flush=True)

def save(state):
    STATE.parent.mkdir(parents=True,exist_ok=True)
    tmp=STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state,sort_keys=True),encoding="utf-8")
    tmp.replace(STATE)
def feedback_label(summary):
    """Display available seller feedback without affecting listing eligibility."""
    period = summary.get("lastTwelveMonth") if isinstance(summary, dict) else None
    if not isinstance(period, dict):
        return "⚠️ Verkäuferbewertungen nicht verfügbar"
    p, n = period.get("totalPositive"), period.get("totalNegative")
    if type(p) is not int or type(n) is not int or min(p,n)<0:
        return "⚠️ Verkäuferbewertungen nicht verfügbar"
    total = p+n
    if not total:
        return "0 Bewertungen (12 Monate) · keine Bewertungsquote"
    pct = 100*p/total
    return f"{pct:.1f}% positiv · {total} Bewertungen (12 Monate)"

def seller_feedback(item, cache):
    seller = item.get("sellerId")
    if not seller:
        return feedback_label(None)
    if seller not in cache:
        try:
            cache[seller] = feedback_label(api(f"users/{int(seller)}/feedback/summary"))
        except (RuntimeError, ValueError, TypeError):
            cache[seller] = feedback_label(None)
    return cache[seller]

def notify(item, mode, rate, feedback):
    auction = item.get("itemType") in AUCTION
    price = (item.get("maxBid") or item.get("openingBid") or item.get("nextBid")) if auction else item.get("buyItNowPrice")
    label = f"**{price/rate:,.2f} €**\n{price:,} SEK".replace(",", " ") if price is not None else "Unbekannt"
    stamp = int(end(item).timestamp())
    url = item.get("itemLink") or item.get("itemUrl") or f"https://www.tradera.com/item/{item['categoryId']}/{item['id']}"
    collection = vintage_collection(item.get("shortDescription") or "")
    author = "TRADERA  /  VINTAGE WATCH" if mode=="vintage" else "TRADERA  /  AUCTION WATCH"
    if collection:
        author = "📚 TRADERA  /  VINTAGE COLLECTION" + ("  /  AUCTION" if mode=="auctions" else "")
    embed = {
        "author": {"name": author},
        "title": (item.get("shortDescription") or "Pokemon")[:256],
        "url": url,
        "color": 0x7C64B8 if collection else (0xC69B55 if mode=="vintage" else 0x348C82),
        "fields": [
            {"name": "💰 Aktuelles Gebot" if auction else "💰 Sofortkauf", "value": label, "inline": True},
            {"name": "🔨 Gebote" if auction else "🏷️ Angebotsart", "value": str(item.get("bidCount", item.get("totalBids", "Unbekannt"))) if auction else "Festpreis", "inline": True},
            {"name": "⏳ Endet", "value": f"<t:{stamp}:R>\n<t:{stamp}:f>", "inline": False},
            {"name": "👤 Verkäufer", "value": feedback, "inline": False},
            {"name": "🔗 Angebot", "value": f"[Auf Tradera ansehen]({url})", "inline": False}
        ],
        "footer": {"text": "Pokémon Marketplace Monitor • EUR-Richtwert ohne Versand und Gebühren"}
    }
    if mode == "vintage" and item.get("startDate"):
        started = int(datetime.fromisoformat(item["startDate"]).timestamp())
        embed["fields"].insert(2, {"name":"🆕 Eingestellt", "value":f"<t:{started}:R>\n<t:{started}:f>", "inline":False})
    links = item.get("imageLinks") or []
    picture = next((x for x in links if isinstance(x,str) and x.startswith("https://")), None) if isinstance(links,list) else None
    if picture:
        embed["image"] = {"url": picture}
    elif (item.get("thumbnailLink") or "").startswith("https://"):
        embed["thumbnail"] = {"url": item["thumbnailLink"]}
    request(os.environ[KEYS[2 if mode=="vintage" else 3]], {"embeds":[embed],"allowed_mentions":{"parse":[]}})
    time.sleep(0.5)
def main():
    global API_COOLDOWNS
    missing=[k for k in KEYS if not os.getenv(k)]
    if missing:
        raise SystemExit("Missing secrets: " + ", ".join(missing))
    rate=fx()
    now=datetime.now(timezone.utc)
    state=json.loads(STATE.read_text()) if STATE.exists() else {}
    # Persist only future method-specific pauses; never reset the listing cursor.
    API_COOLDOWNS = state.setdefault("tradera_api_cooldowns", {})
    for method, until in list(API_COOLDOWNS.items()):
        if until <= time.time():
            del API_COOLDOWNS[method]
    seller_cache={}
    failures=[]
    deferred=[]
    for mode in ("auctions","vintage"):
        try:
            seen=state.setdefault(mode,{})
            for key, expiry in list(seen.items()):
                if datetime.fromisoformat(expiry)<now-timedelta(days=7):
                    del seen[key]
            if mode=="vintage":
                # Search results currently omit startDate. Do not spend search
                # quota when the detail endpoint is paused.
                check_api_cooldown("items/{id}")
                scan_vintage(state,rate,now,seller_cache)
                continue
            scanned=state.setdefault("scanned_"+mode,{})
            for item_id, updated in list(scanned.items()):
                if datetime.fromisoformat(updated)<now-timedelta(days=14):
                    del scanned[item_id]
            previously_scanned=set(scanned)
            found={}
            for query in AUCTION_SEARCH_TERMS:
                for item in search(query,mode,rate,now,previously_scanned):
                    scanned[str(item["id"])]=now.isoformat()
                    title = item.get("shortDescription") or ""
                    if not query and favorite_set_decision(title) is not True and not original_art_promos(title) and rare_promo_decision(title) is not True:
                        continue
                    if not targeted_query_matches(query, title):
                        continue
                    if eligible(item,mode,rate,now):
                        found[str(item["id"])]=item
            count=0
            for key,item in found.items():
                if key in seen: continue
                feedback = seller_feedback(item,seller_cache)
                notify(item,mode,rate,feedback)
                seen[key]=end(item).isoformat()
                save(state)
                count+=1
            save(state)
            print(mode, "notified", count)
        except TraderaRateLimited as exc:
            deferred.append(mode)
            print(f"::warning::{mode} postponed: {exc}; notification state and last complete scan retained", flush=True)
            save(state)
        except Exception as exc:
            failures.append(mode)
            print(f"ERROR: {mode}: {type(exc).__name__}: {exc}", flush=True)
    if deferred:
        print("INCOMPLETE — postponed by Tradera rate limit: " + ", ".join(deferred), flush=True)
    if failures:
        raise SystemExit("Failed monitor scan(s): " + ", ".join(failures))
if __name__=="__main__":
    main()

