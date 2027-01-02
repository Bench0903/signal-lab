"""Shared rare-promo watchlist, independent of the 22 favorite Pokémon.

Strong printed IDs or release names, not an appraisal or authenticity check.
Explicit series names are accepted even without a grade or a Pokémon keyword.
"""
import re
from functools import lru_cache

try:
    from .favorite_cards import norm, LANG_OTHER, LANG_EN, LANG_JA, SPECIES_RE
except ImportError:
    from favorite_cards import norm, LANG_OTHER, LANG_EN, LANG_JA, SPECIES_RE

# All 32 Japanese PLAY prints; Daisuki exclusive and additional distributed IDs.
PLAY_CARDS = (
    "Regice ex", "Regirock ex", "Registeel ex", "Plusle", "Minun", "Celebi ex",
    "Mew ex", "Pokémon Card Fan", "Moltres ex", "Articuno ex", "Zapdos ex",
    "'s Celebi", "'s Mew", "'s Jirachi", "Cyclone Energy", "Boost Energy",
    "Warp Energy", "Master Ball", "'s Kyogre", "'s Groudon", "'s Rayquaza",
    "Vaporeon Gold Star", "Jolteon Gold Star", "Flareon Gold Star",
    "Espeon Gold Star", "Umbreon Gold Star", "Kyogre ex", "Groudon ex",
    "Rayquaza ex", "Ho-Oh ex", "Lugia ex", "Jirachi ex",
)
DAISUKI_IDS = {
    "PCG-P": (96,), "DPt-P": (16,45,46), "L-P": (14,15,17,19,20,21,44,53,54,55),
    "DP-P": (93,94,95),
}
# Club, regional, magazine, contest, and early English tournament releases.
# Broad families are intentionally series-level: later relevant prints (Art Academy,
# Victory Cup, Champions Festival) are included, but generic modern promos are not.
SERIES = {
    "Fan Club numbered / no rarity": r"\bimakuni\b(?=.*(?<![\d/])0*18\s*/\s*p\b)|\bshining[\s-]*magikarp\b(?=.*\bno[\s-]*rarity\b)",
    "Fan Club": r"\b(?:fan[\s-]*club|500[\s-]*get|700[\s-]*get|600[\s-]*get)\b(?=.*\b(?:eevee|evoli|porygon|magikarp|karpador|imakuni|touch|present|2000|1999|2001|2002|get)\b)|\b(?:shining[\s-]*imakuni|touch[\s-]*change|tropical[\s-]*present|new[\s-]*(?:year|century)[\s-]*present)\b|(?:ポケモンカードファンクラブ|ひかるイマクニ)",
    "Players Club": r"\bplayers?[\s'-]*club\b|ポケモンカードゲームプレイヤーズ",
    "Daisuki Club": r"\bdaisuk[ie][\s-]*club\b|\bmaster[’']?s[\s-]*scroll\b|ポケモンだいすきクラブ",
    "McDonald's numbered Umbreon": r"\b(?:umbreon|nachtara)\b(?=.*(?<![\d/])0*25\s*/\s*p\b)",
    "McDonald's e-Series": r"\bmcdonald[’']?s?\b(?=.*\b(?:2002|e[\s-]*(?:series|card|reader)|025\s*/\s*p)\b)|\b2002\b(?=.*\bmcdonald)|マクドナルド(?=.*2002)",
    "Starter Triple Get numbered": r"\b(?:venusaur|bisaflor)\b(?=.*(?<![\d/])0*12\s*/\s*p\b)|\b(?:blastoise|turtok)\b(?=.*(?<![\d/])0*13\s*/\s*p\b)|\b(?:charizard|glurak)\b(?=.*(?<![\d/])0*14\s*/\s*p\b)",
    "e-Series lottery": r"\b(?:e[\s-]*(?:series|card|reader)|2002|2001|charizard|blastoise|venusaur)\b(?=.*\b(?:lottery|lotto|lotterie)\b)|\b(?:lottery|lotto|lotterie)\b(?=.*\b(?:e[\s-]*(?:series|card|reader)|2002|2001|charizard|blastoise|venusaur)\b)|\b(?:triple[\s-]*get|fan[\s-]*club[\s-]*lottery)\b",
    "Illustration Contest / Art Academy": r"\b(?:illustration[\s-]*contest|illustrator[\s-]*contest|drawing[\s-]*contest|art[\s-]*academy|card[\s-]*design[\s-]*contest|illustration[\s-]*competition)\b|イラストコンテスト",
    "Pal City": r"\bpal[\s-]*city\b|パルシティ",
    "ANA airline": r"\b(?:ana[\s-]*(?:promo|airlines?|flight|pikachu|dragonite|articuno|moltres|zapdos)|(?:pikachu|dragonite|articuno|moltres|zapdos)[\s-]*ana|all[\s-]*nippon[\s-]*airways)\b|\bana\b(?=.*\b(?:199[89]|200[0-6])\b)",
    "How I Became a Pokémon Card": r"\b(?:how[\s-]*i[\s-]*became|how[\s-]*i[\s-]*became[\s-]*a[\s-]*pokemon[\s-]*card|natta[\s-]*wake|manga[\s-]*promo)\b|ポケモンカードになったワケ",
    "Trade Please / CD promos": r"\b(?:trade[\s-]*please|cd[\s-]*(?:promo|promotional|collection)|(?:charizard|blastoise|venusaur|snorlax|mewtwo|pikachu|porygon)[\s-]*cd)\b|とりかえっこプリーズ",
    "University Magikarp": r"\b(?:tamamushi|university[\s-]*magikarp|magikarp[\s-]*university|karpador[\s-]*universit[aä]t)\b|タマムシ大学",
    "Tropical Wind / Lucky Stadium / Pokémon Center": r"\b(?:tropical[\s-]*wind|lucky[\s-]*stadium)\b|\bpokemon[\s-]*center\b(?=.*\b(?:new[\s-]*york|2001|2002|#?0?40\s*/\s*p|#40|wotc)\b)",
    "Trophy promos": r"\b(?:mysterious[\s-]*pearl|miracle[\s-]*diamond|victory[\s-]*orb|victory[\s-]*medal|victory[\s-]*cup|tropical[\s-]*tidal[\s-]*wave|champions?[\s-]*festival)\b",
    "VS Series / Movie VS": r"\bvs\b(?=.*\b2001\b)|\b2001\b(?=.*\bvs\b)|\b(?:vs[\s-]*(?:series|set|pack)|(?:movie|film|commemoration)[\s-]*(?:commemoration[\s-]*)?vs|(?:lance|karen|will|clair|bruno|morty|falkner|janine|koga|sabrina|chuck|jasmine|pryce|bugsy|whitney)[’']?s[\s-]*\w+\b.*\b(?:vs|2001))\b|劇場版",
    "World Champions Pack": r"\b(?:world[\s-]*champions[\s-]*pack|wcp)\b",
    "Gift Box ex cards": r"\bgift[\s-]*box\b(?=.*\b(?:ex|gold[\s-]*star|holo|promo|[0-9]{1,3}\s*/\s*[0-9]{1,3})\b)|\b(?:ex|gold[\s-]*star)\b(?=.*\bgift[\s-]*box\b)",
    "Movie Anniversary Sheets": r"\b(?:movie[\s-]*(?:anniversary|commemoration)|(?:10th|tenth|11th|12th|13th)[\s-]*(?:movie[\s-]*)?(?:anniversary|commemoration)|(?:movie|film)[\s-]*premium[\s-]*(?:sheet|file))\b",
    "POP Series 1–9": r"\bpop[\s-]*(?:series[\s-]*)?[1-9](?![0-9])\b|\bpop[\s-]*series\b|\bpokemon[\s-]*organized[\s-]*play\b(?=.*\b200[4-9]\b)",
    "Best of Game / Winner": r"\bbest[\s-]*of[\s-]*game\b|\bwinner\b(?=.*\b(?:200[2-9]|2010|wotc|rocket|dark[\s-]*(?:venusaur|ivysaur)|electabuzz|hitmonchan|professor[\s-]*elm|league|battle[\s-]*road)\b)",
    "W Stamp": r"\b(?:w[\s-]*stamp(?:ed)?|w[\s-]*promo|wizards[\s-]*stamp(?:ed)?|gold[\s-]*w[\s-]*stamp)\b",
    "Poké Card Creator numbered": r"\b(?:treecko|geckarbor)\b(?=.*(?<![\d/])0*1\s*/\s*5\b)|\b(?:wurmple|waumpel)\b(?=.*(?<![\d/])0*2\s*/\s*5\b)|\b(?:torchic|flemmli)\b(?=.*(?<![\d/])0*3\s*/\s*5\b)|\b(?:mudkip|hydropi)\b(?=.*(?<![\d/])0*4\s*/\s*5\b)|\bpikachu\b(?=.*(?<![\d/])0*5\s*/\s*5\b)",
    "Poké Card Creator Pack": r"\bpoke(?:mon)?[\s-]*card[\s-]*creator\b",
    "Pokémon Rumble": r"\bpokemon[\s-]*rumble\b|\brumble\b(?=.*\b(?:2009|1[0-6]\s*/\s*16|[1-9]\s*/\s*16)\b)",
    "Southern Islands": r"\bsouthern[\s-]*islands\b|サザンアイランド",
    "Worlds and Staff promos": r"\b(?:world[\s-]*championships?|worlds)\b(?=.*\b(?:staff|competitor|promo|tropical|festival)\b)|\b(?:staff|competitor)\b(?=.*\b(?:world[\s-]*championships?|worlds|prerelease|pre[\s-]*release)\b)|\b(?:prerelease|pre[\s-]*release)\b(?=.*\bstaff\b)",
    "Battle Road / League / Professor": r"\b(?:battle[\s-]*road|professor[\s-]*program|league[\s-]*(?:winner|reward|promo|staff))\b",
    "Vintage prerelease / E3": r"\b(?:pre[\s-]*release\b(?=.*\b(?:clefable|aerodactyl|1999|200[0-9]|2010)\b)|e3\b(?=.*\bpikachu\b)|pikachu\b(?=.*\be3\b))",
    "Vintage Black Star Promos": r"\b(?:wotc|wizards|nintendo)[\s-]*(?:black[\s-]*star[\s-]*)?promo(?:s|tional)?\b|\bblack[\s-]*star[\s-]*promo\b(?=.*\b(?:199[89]|200[0-9]|2010)\b)",
    "Vintage Box Toppers": r"\bbox[\s-]*topper\b(?=.*\b(?:legendary[\s-]*collection|skyridge|aquapolis|expedition|200[23])\b)|\b(?:legendary[\s-]*collection|skyridge|aquapolis|expedition)\b(?=.*\bbox[\s-]*topper\b)",
    "Nintendo Kyogre / Groudon ex": r"\b(?:kyogre|groudon)\s*ex\b(?=.*\b(?:001|002)\b)(?=.*\b(?:promo|2003|2004|nintendo|black[\s-]*star)\b)",
}
RULES = {k: re.compile(v) for k,v in SERIES.items()}
# Tradera OR queries: narrow tokens across the families; titles are checked locally.
RARE_PROMO_SEARCH_TERMS = (
    "daisuki daisuke play fanclub players だいすきクラブ scroll",
    "lottery triple tamamushi corocoro mcdonald mcdonalds ana palcity tropical imakuni",
    "rumble southern bestofgame winner prerelease victory wcp academy",
    "pal tradeplease stadium pearl diamond orb tidal festival",
    "creator contest professor staff league wizards e3 manga treecko wurmple torchic mudkip",
    "gift movie commemoration vs cd pop stamp",
)
# Broad tokens only become alerts if the actual title matches the rules.
NOISE = re.compile(r"\b(?:proxy|fake|replica|replika|repro(?:duction)?|reprint|custom|fan[\s-]*art|orica|unofficial|metal[\s-]*card|gold[\s-]*plated|digital|online[\s-]*code|poster|affisch|art[\s-]*print|canvas|magnet|keychain|nyckelring|phone[\s-]*case|mug|plush|figur(?:e|ine|er|ines)|sticker|sleeves?|playmat|booster(?:s|pack)?|display|sealed[\s-]*(?:box|pack|deck)|world[\s-]*championships?[\s-]*(?:deck|replica)|celebrations|25th|30th|vmax|vstar|gx|swsh|sv[\s-]*p|prize[\s-]*pack|scarlet[\s-]*(?:and|&)?[\s-]*violet)\b")
MODERN_YEAR = re.compile(r"\b(?:201[1-9]|202[0-9])\b")
MODERN_ALLOWED = {"Illustration Contest / Art Academy", "Trophy promos", "Worlds and Staff promos"}
# eBay's singles category contains every TCG, not just Pokémon. These
# explicit franchise markers must never be treated as Pokémon promo releases,
# even when a title contains a coincidental card number or search keyword.
OTHER_TCG = re.compile(
    r"\b(?:mtg|magic[\s:.-]*the[\s.-]*gathering|magic[\s:.-]*gathering|magic[\s-]*(?:tcg|cards?|die[\s-]*zusammenkunft)"
    r"|yu[\s-]*gi[\s-]*oh|ygo|duel[\s-]*monsters|lorcana|digimon|one[\s-]*piece|dragon[\s-]*ball"
    r"|flesh[\s-]*(?:and|&)[\s-]*blood|fab[\s-]*tcg|weiss[\s-]*schwarz|weiß[\s-]*schwarz"
    r"|cardfight[\s!-]*vanguard|battle[\s-]*spirits[\s-]*saga|star[\s-]*wars[\s-]*(?:unlimited|destiny|tcg)"
    r"|final[\s-]*fantasy[\s-]*(?:tcg|trading[\s-]*card|card[\s-]*game)|force[\s-]*of[\s-]*will"
    r"|altered[\s-]*tcg|union[\s-]*arena|shadowverse|hololive[\s-]*ocg|wixoss|duel[\s-]*masters"
    r"|grand[\s-]*archive|sorcery[\s-]*contested[\s-]*realm|gundam[\s-]*card[\s-]*game"
    r"|star[\s-]*trek[\s-]*(?:ccg|tcg)|disney[\s-]*lorcana|wwe|royal[\s-]*rumble)\b"
    r"|" + "|".join(re.escape(norm(name)) for name in (
        "遊戯王","デジモンカード","ワンピースカード","マジック：ザ・ギャザリング"))
)
# Slash/hyphen-separated PLAY IDs are distinctive. A plain number followed by
# the English word "play" is ambiguous (e.g. "BBD-29 Play of the Game").
# Never take a trailing fragment of a different alphanumeric card code.
PLAY_ID = re.compile(r"(?<![\w/-])0*(\d{1,3})(\s*/\s*|\s*-\s*|\s+)play\b(?![\s-]+of[\s-]+the[\s-]+game\b)")
# "LP" without a slash/hyphen is also a common condition abbreviation
# (lightly played). Only accept a loose version in an explicit Club context.
DAISUKI_ID = re.compile(r"(?<![\w/-])0*(\d{1,3})(\s*/\s*|\s*-\s*|\s+)((?:pcg|dpt|dp|l)[\s-]*p)\b")
PLAY_CONTEXT = re.compile(
    r"\bpokemon(?:[- ]?(?:kort(?:en|et)?|kart(?:e|en)|cards?))?\b|ポケモン|ホケモン"
    r"|\bplayers?[\s'-]*club\b|\b(?:regice|regirock|registeel|plusle|minun|jirachi|kyogre|groudon"
    r"|moltres|articuno|zapdos|vaporeon|jolteon|flareon|aquana|blitza|flamara|arktos|lavados"
    r"|master[\s-]*ball|cyclone[\s-]*energy|boost[\s-]*energy|warp[\s-]*energy)\b"
    r"|" + "|".join(re.escape(norm(name)) for name in (
        "レジアイス","レジロック","レジスチル","プラスル","マイナン","ジラーチ","カイオーガ","グラードン",
        "ファイヤー","フリーザー","サンダー","シャワーズ","サンダース","ブースター","マスターボール"))
)

def other_tcg(title):
    return bool(OTHER_TCG.search(norm(title or "")))

def play_context(t):
    return bool(PLAY_CONTEXT.search(t) or any(rx.search(t) for rx in SPECIES_RE.values()))

@lru_cache(maxsize=16384)
def rare_promo_decision(title):
    """True for watched releases, False for explicit invalid claims, None otherwise."""
    t = norm(title or "")
    if OTHER_TCG.search(t):
        return False
    series = {name for name,rx in RULES.items() if rx.search(t)}
    play = PLAY_ID.search(t)
    if play and not ("/" in play[2] or "-" in play[2] or play_context(t)):
        play = None
    daisuki = DAISUKI_ID.search(t)
    # A slash or the printed hyphenated suffix supports number-only listings.
    # Unpunctuated condition shorthand must not identify a Club promo by itself.
    if daisuki and not ("/" in daisuki[2] or "-" in daisuki[2] or "-" in daisuki[3]
                        or "Daisuki Club" in series):
        daisuki = None
    suffix = re.sub(r"[\s-]+", "", daisuki[3]) if daisuki else ""
    daisuki_match = bool(daisuki and int(daisuki[1]) in
                         next((ids for key,ids in DAISUKI_IDS.items()
                               if norm(key).replace("-", "") == suffix), ()))
    if not (series or play or daisuki_match):
        return None
    if NOISE.search(t) or (LANG_OTHER.search(t) and not (LANG_EN.search(t) or LANG_JA.search(t))):
        return False
    if play and not 1 <= int(play[1]) <= 32:
        return False
    if (play or daisuki_match or series & {"Players Club","Daisuki Club","Fan Club"}) and LANG_EN.search(t) and not LANG_JA.search(t):
        return False
    if series & {"McDonald's numbered Umbreon","Starter Triple Get numbered","Fan Club numbered / no rarity"} and LANG_EN.search(t) and not LANG_JA.search(t):
        return False
    if series & {"Poké Card Creator numbered","Poké Card Creator Pack","W Stamp"} and LANG_JA.search(t) and not LANG_EN.search(t):
        return False
    if MODERN_YEAR.search(t) and not series & MODERN_ALLOWED:
        return False
    if play or daisuki_match:
        return True
    if daisuki and "Daisuki Club" in series and not daisuki_match:
        return False
    return bool(series)

def rare_release_reference(title):
    """Remove only authentic release-name wording from product-noise checks."""
    if rare_promo_decision(title) is not True:
        return title
    t = norm(title)
    if re.search(r"\b(?:unopened|versiegelt|ungeoffnet|ooppnad|complete[\s-]*box|factory[\s-]*sealed)\b",t):
        return t
    t = re.sub(r"\b(?:gift[\s-]*box|poke(?:mon)?[\s-]*card[\s-]*creator[\s-]*pack|nintendo[\s-]*(?:black[\s-]*star[\s-]*)?promo|world[\s-]*champions[\s-]*pack)\b","promo card",t)
    return t
