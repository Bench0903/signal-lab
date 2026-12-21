"""Exact favorite-card watchlist for the 17 requested vintage sets.

Numbers and actual print variants are versioned in favorite_cards.json.
The classifier is tri-state: True = wanted, False = known but unwanted or
inconsistent with an authentic print, None = outside the watchlist (keep other monitor rules).
"""
import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

CATALOG = json.loads(Path(__file__).with_name("favorite_cards.json").read_text(encoding="utf-8"))
FAVORITE_SETS = CATALOG["sets"]

# OR is supported by Tradera's REST search mode. Grouping names covers terse
# titles outside the usual Pokémon category without hundreds of API requests.
FAVORITE_SEARCH_TERMS = (
    "charizard glurak pikachu gengar rayquaza umbreon nachtara",
    "mew mewtwo mewtu lugia dragonite dragoran gyarados garados",
    "eevee evoli latias latios mimikyu mimigma ho-oh hooh",
    "tyranitar despotar giratina celebi psyduck enton magikarp karpador espeon psiana snorlax relaxo",
    "リザードン ピカチュウ ゲンガー レックウザ ブラッキー ミュウ ミュウツー ルギア カイリュー ギャラドス",
    "イーブイ ラティアス ラティオス ミミッキュ ホウオウ バンギラス ギラティナ セレビィ コダック コイキング エーフィ カビゴン",
    "skyridge aquapolis expedition legendary neo holon delta unseen deoxys firered leafgreen rocket guardians frontiers maker keepers",
)

SPECIES_ALIASES = {
    "charizard": ("charizard", "glurak", "lizardon", "リザードン"),
    "pikachu": ("pikachu", "ピカチュウ"),
    "gengar": ("gengar", "gangar", "ゲンガー"),
    "rayquaza": ("rayquaza", "レックウザ"),
    "umbreon": ("umbreon", "nachtara", "blacky", "ブラッキー"),
    "mew": ("mew", "ミュウ"),
    "mewtwo": ("mewtwo", "mewtu", "ミュウツー"),
    "lugia": ("lugia", "ルギア"),
    "dragonite": ("dragonite", "dragoran", "kairyu", "カイリュー"),
    "gyarados": ("gyarados", "garados", "ギャラドス"),
    "eevee": ("eevee", "evoli", "イーブイ"),
    "latias": ("latias", "ラティアス"),
    "latios": ("latios", "ラティオス"),
    "mimikyu": ("mimikyu", "mimigma", "ミミッキュ"),
    "ho-oh": ("ho-oh", "ho oh", "hooh", "ホウオウ"),
    "tyranitar": ("tyranitar", "despotar", "bangiras", "バンギラス"),
    "giratina": ("giratina", "ギラティナ"),
    "celebi": ("celebi", "セレビィ"),
    "psyduck": ("psyduck", "enton", "koduck", "コダック"),
    "magikarp": ("magikarp", "karpador", "koiking", "コイキング"),
    "espeon": ("espeon", "psiana", "eifie", "エーフィ"),
    "snorlax": ("snorlax", "relaxo", "kabigon", "カビゴン"),
}

def norm(s):
    return "".join(c for c in unicodedata.normalize("NFKD", s.lower()) if not unicodedata.combining(c))

def species_alias(alias, species):
    a=norm(alias)
    if a.isascii():
        if species=="ho-oh":
            return r"\bho[\s-]*oh\b"
        return r"\b"+re.escape(a)+r"(?:[- ]?(?:kort(?:en|et)?|kart(?:e|en)|cards?))?\b"
    return re.escape(a)+(r"(?!ツー)" if species=="mew" else "")

SPECIES_RE = {s:re.compile("|".join(species_alias(a,s) for a in aliases))
              for s,aliases in SPECIES_ALIASES.items()}

def alias_pattern(value):
    s=norm(value)
    # Allow punctuation, spacing, hyphens, "&" vs "and", and compact spellings.
    pieces=re.findall(r"[\w]+",s)
    if not pieces:
        raise ValueError("Empty set alias")
    if s.isascii():
        # Avoid short, generic set codes unless they are meaningful four-letter aliases.
        if len("".join(pieces))<=2 and s not in ("e1","e2","e3","e4","e5"):
            return re.compile(r"(?!)")
        tokens=[re.escape(x) for x in pieces if x!="and"]
        return re.compile(r"(?<!\w)"+r"[\s,./'&_-]*(?:and[\s,./'&_-]*)?".join(tokens)+r"(?!\w)")
    return re.compile(r"[\s、・,./'&_-]*".join(re.escape(x) for x in pieces))

def component(t):
    t=re.sub(r"[\s-]+","",t.lower())
    m=re.fullmatch(r"([hs]?)(0*\d+)",t)
    return m.group(1)+str(int(m.group(2))) if m else t

FULL_NUMBER = re.compile(r"(?<![\w/])([hs]?\s*\d{1,3})\s*(?:/|\bof\b|-)\s*([h]?\s*\d{1,3}|play|(?:pcg|adv)[\s-]*p|p)(?![\w/])")
DEX_NUMBER = re.compile(r"\b(?:no\.?|nr\.?)\s*0*(\d{1,3})(?!\d)")
SHORT_MARKED = re.compile(r"(?<![\w/])(?:#\s*(?:[hs]\s*)?\d{1,3}|[hs]\s*\d{1,3})(?![\w/])")
SHORT_BARE = re.compile(r"(?<![\w/])\d{1,3}(?![\w/])")
GRADE = re.compile(r"\b(?:psa|bgs|cgc|sgc|ace|beckett|gsg|aog|pca|mgt)\s*[:#-]?\s*(?:10|[1-9])(?:[.,]5)?\b")
LANG_JA = re.compile(r"\b(?:japanese|japanisch|japanska|japan|jpn|jap|jp)\b|日本語")
LANG_EN = re.compile(r"\b(?:english|englisch|engelska|engl|eng)\b")
LANG_OTHER = re.compile(r"\b(?:german|deutsch|tyska|french|franzosisch|franska|italian|italienisch|italienska|spanish|spanisch|spanska|portuguese|portugiesisch|korean|koreanisch|chinese|chinesisch|chinese|russian|russisch)\b")
NON_HOLO = re.compile(r"\b(?:non[\s-]*(?:holo|foil)|no[\s-]*(?:holo|foil)|not[\s-]*holo|unholo|ej[\s-]*holo|icke[\s-]*holo|ohne[\s-]*holo|non[\s-]*holographic)\b")
REVERSE = re.compile(r"\b(?:reverse(?:[\s-]*(?:holo|foil))?|rev[\s.-]*holo|rh|firework(?:s)?|set[\s-]*stamp(?:ed)?|stamped|set[\s-]*logo|energy[\s-]*symbol)\b")
HOLO = re.compile(r"\b(?:holo(?:s|foil|graphic|grafisk)?|foil|holografisk|glittrig|kosmos|cosmos)\b|キラ")
FAKE_MODERN = re.compile(r"\b(?:proxy|fake|replica|replika|repro(?:duction)?|reprint|custom|fan[\s-]*art|orica|unofficial|metal[\s-]*card|gold[\s-]*plated|digital|online[\s-]*code|vmax|vstar|gx|celebrations|25th|30th|swsh|sv[\s-]*p|scarlet[\s-]*(?:and|&)?[\s-]*violet|shining[\s-]*(?:legends|fates))\b")
SHINING = re.compile(r"\bshining\b|ひかる")
GOLD = re.compile(r"\bgold[\s-]*star\b|[☆★]")
CRYSTAL = re.compile(r"\bcrystal\b(?![\s-]*guardians)")
EX_CARD = re.compile(r"\b(?:charizard|glurak|gengar|gyarados|garados|rayquaza|mew|mewtwo|mewtu|snorlax|relaxo|espeon|psiana|ho[\s-]*oh|lugia|tyranitar|despotar|umbreon|nachtara|celebi|dragonite|dragoran|latias|latios)\s*ex\b|(?:リザードン|ゲンガー|ギャラドス|レックウザ|ミュウツー|ミュウ|カビゴン|エーフィ|ホウオウ|ルギア|バンギラス|ブラッキー|セレビィ|カイリュー|ラティアス|ラティオス)\s*ex\b")
BOX_TOPPER = re.compile(r"\bbox[\s-]*topper\b")

def number_key(a,b):
    a,b=component(a),component(b)
    if a.startswith("h") and b.isdecimal():
        b="h"+b
    return (a,b)

def card_id(number):
    f=FULL_NUMBER.fullmatch(norm(number))
    if f:
        return ("full",number_key(*f.groups()))
    d=DEX_NUMBER.fullmatch(norm(number))
    if d:
        return ("dex",str(int(d.group(1))))
    return ("short",component(number))

SET_RULES=[]
for _set in FAVORITE_SETS:
    _aliases=tuple(alias_pattern(a) for a in _set["aliases"])
    _cards=tuple((_card,card_id(_card["number"])) for _card in _set["cards"])
    SET_RULES.append((_set,_aliases,_cards))

def title_kind(t):
    if SHINING.search(t) and not re.search(r"\bshining[\s-]*(?:legends|fates)\b",t):
        return "shining"
    if GOLD.search(t):
        return "gold"
    if CRYSTAL.search(re.sub(r"\b(?:miracle[\s-]*crystal|crystal[\s-]*guardians)\b"," ",t)):
        return "crystal"
    t_without_ex_set=re.sub(r"\bex[\s-]+(?:firered|fire[\s-]+red|team[\s-]+rocket|deoxys|unseen|delta|legend|holon|crystal|dragon|power)\b"," ",t)
    if EX_CARD.search(t_without_ex_set):
        return "ex"
    if BOX_TOPPER.search(t):
        return "box_topper"
    return None

def accepted_variant(cards,t):
    if not cards:
        return False
    if LANG_OTHER.search(t) and not (LANG_JA.search(t) or LANG_EN.search(t)):
        return False
    if FAKE_MODERN.search(t):
        return False
    if NON_HOLO.search(t):
        return any("plain" in c["finish"] for c in cards)
    if REVERSE.search(t):
        return any("reverse" in c["finish"] for c in cards)
    if HOLO.search(t):
        return any("holo" in c["finish"] or "reverse" in c["finish"] for c in cards)
    # A favorite from a target set is wanted regardless of its finish.
    # A seller is not required to mention holo, reverse or non-holo.
    return True

@lru_cache(maxsize=16384)
def favorite_set_decision(title):
    t=norm(title or "")
    named={s for s,p in SPECIES_RE.items() if p.search(t)}
    # Match the user's requested language where it is explicitly identified.
    # "English Japanese" titles may name multiple cards; leave both candidates.
    ja,en=bool(LANG_JA.search(t)),bool(LANG_EN.search(t))
    rows=SET_RULES
    if ja!=en:
        rows=[r for r in rows if r[0]["language"]==("ja" if ja else "en")]
    # Scope by set name, including JP set titles and their English counterparts.
    scoped=[r for r in rows if any(p.search(t) for p in r[1])]
    stripped=GRADE.sub(" ",t)
    fractions={number_key(*m.groups()) for m in FULL_NUMBER.finditer(stripped)}
    dex={str(int(m.group(1))) for m in DEX_NUMBER.finditer(stripped)}
    without_fractions=FULL_NUMBER.sub(" ",stripped)
    marked={component(m.group().replace("#","")) for m in SHORT_MARKED.finditer(without_fractions)}
    kind=title_kind(t)
    def matching(pool):
        return [(c,num) for _,_,cards in pool for c,num in cards
                if not named or c["species"] in named]
    def choose_kind(candidates):
        if not kind:
            return candidates
        matches=[(c,n) for c,n in candidates if c["kind"]==kind]
        return matches
    if fractions:
        # The Japanese Gift Box's 001/002 and 002/002 IDs are easily confused
        # with ordinary "1/2" and "2/2" cards. Keep the existing stricter rule.
        if fractions & {("1","2"),("2","2")} and not re.search(r"(?<!\d)00[12]\s*/\s*002(?!\d)|\bgift[\s-]*box\b|\b2005\b|\bgold[\s-]*star\b|[☆★]",t):
            fractions-= {("1","2"),("2","2")}
            if not fractions:
                return None
        if not scoped and not named:
            return None  # a plain number alone is not a unique TCG identity
        pool=matching(scoped or rows)
        matches=[(c,n) for c,n in pool if n[0]=="full" and n[1] in fractions]
        if matches:
            matches=choose_kind(matches)
            return accepted_variant([c for c,_ in matches],t)
        # A known target set with a mismatched number is not rescued by the old
        # broad vintage filter, even if its title happens to contain "holo".
        return False if scoped and named else None
    if scoped:
        pool=matching(scoped)
        if not pool:
            return False if named else None
        # No. 249 on an old Japanese card is the Pokédex number, not a set ID.
        if dex:
            matches=[(c,n) for c,n in pool if n[0]=="dex" and n[1] in dex]
            if matches:
                return accepted_variant([c for c,_ in choose_kind(matches)],t)
        # Remove set aliases before looking for bare set numbers; e.g. Neo 4
        # and a PSA grade must never be treated as the printed card number.
        remaining=without_fractions
        for _,aliases,_ in scoped:
            for p in aliases:
                remaining=p.sub(" ",remaining)
        bare={component(m.group()) for m in SHORT_BARE.finditer(remaining)}
        short=marked|bare
        if short:
            matches=[(c,n) for c,n in pool if
                     (n[0]=="full" and n[1][0] in short) or
                     (n[0]=="short" and n[1] in short) or (n[0]=="dex" and n[1] in short)]
            if matches:
                return accepted_variant([c for c,_ in choose_kind(matches)],t)
            if marked or (bare and named):
                return False
        if not named:
            return None
        return accepted_variant([c for c,_ in choose_kind(pool)],t)
    if named and marked:
        # H-series card IDs are safe with the Pokémon name even without a set.
        holo_ids={n for n in marked if n.startswith("h")}
        if holo_ids:
            matches=[(c,n) for c,n in matching(rows)
                     if n[0]=="full" and n[1][0] in holo_ids]
            if matches:
                return accepted_variant([c for c,_ in choose_kind(matches)],t)
    if named and kind in ("shining","crystal"):
        # The named historic special cards are themselves distinctive.
        matches=[(c,n) for c,n in matching(rows) if c["kind"]==kind]
        if matches:
            return accepted_variant([c for c,_ in matches],t)
    return None

def favorite_release_reference(title):
    """Only exempt release words on an explicitly numbered JP single card."""
    t=norm(title)
    if favorite_set_decision(t) is not True:
        return False
    numbers={number_key(*m.groups()) for m in FULL_NUMBER.finditer(t)}
    named={s for s,p in SPECIES_RE.items() if p.search(t)}
    if not named or not numbers:
        return False
    return any(s["language"]=="ja" and ("deck" in s["id"] or "gift-box" in s["id"])
               and any(c["species"] in named and n[0]=="full" and n[1] in numbers
                       for c,n in cards)
               for s,_,cards in SET_RULES)
