"""Country flags for live TV. A folder is one IPTV list from Settings, a category is a group inside it.
A channel shows the flag of its category, or else the flag of its folder."""
import functools
import json
import re
from pathlib import Path

from . import db

FILE = Path(__file__).resolve().parent.parent / "web" / "vendor" / "flags.json"


@functools.lru_cache(maxsize=1)
def all_flags() -> dict[str, str]:
    return json.loads(FILE.read_text("utf-8"))


# How providers write a country in front of a folder name, where that is not simply its code.
CODES = {"UK": "gb", "EN": "gb", "ENG": "gb", "GBR": "gb", "SCO": "gb-sct", "WAL": "gb-wls", "USA": "us", "NLD": "nl", "NED": "nl", "HOL": "nl", "BEL": "be",
         "VL": "be", "FRA": "fr", "GER": "de", "DEU": "de", "ALM": "de", "ESP": "es", "SPA": "es", "ITA": "it", "POR": "pt", "AR": "arab", "ARA": "arab", "ARB": "arab",
         "TUR": "tr", "POL": "pl", "ROM": "ro", "ROU": "ro", "RUS": "ru", "UKR": "ua", "GRE": "gr", "GRC": "gr", "SWE": "se", "DEN": "dk", "DNK": "dk", "NOR": "no",
         "FIN": "fi", "SUI": "ch", "SWI": "ch", "CHE": "ch", "AUT": "at", "CRO": "hr", "HRV": "hr", "SRB": "rs", "BIH": "ba", "BUL": "bg", "BGR": "bg", "HUN": "hu",
         "CZE": "cz", "SVK": "sk", "SLO": "si", "SVN": "si", "ALB": "al", "KOS": "xk", "MKD": "mk", "MAR": "ma", "MOR": "ma", "DZA": "dz", "ALG": "dz", "TUN": "tn",
         "EGY": "eg", "LEB": "lb", "SYR": "sy", "IRQ": "iq", "KSA": "sa", "UAE": "ae", "QAT": "qa", "KUR": "iq-kr", "KU": "iq-kr", "IRN": "ir", "AFG": "af",
         "PAK": "pk", "IND": "in", "BRA": "br", "MEX": "mx", "ARG": "ar", "CAN": "ca", "AUS": "au", "ISR": "il", "IRL": "ie", "SUR": "sr", "CHN": "cn", "JPN": "jp", "KOR": "kr"}
# Codes of countries that in a playlist nearly always mean something else.
NOT_A_COUNTRY = {"TV", "FM", "AI", "HD", "CD", "MY", "AM", "PM", "TO", "SO", "NO", "IS", "ID", "IM", "LA", "ME", "MS", "MC", "PS", "SC", "VC", "VG", "GG", "AS", "AD", "CC", "BM", "NF", "UN", "EU"}
NAMES = {
    "nederland|netherlands|holland|dutch|pays-?bas|niederlande": "nl", "belgi[eëquµ]+|belgium|belgique|vlaanderen|wallonie|flemish|vlaams": "be", "france|frankrijk|french|frans|français": "fr",
    "duitsland|germany|deutschland|german|allemagne": "de", "united kingdom|great britain|england|engeland|british|verenigd koninkrijk": "gb", "schotland|scotland": "gb-sct",
    "united states|amerika|america|verenigde staten|american": "us", "spanje|spain|españa|espana|spanish|espagne": "es", "itali[aeë]|italy|italian|italie": "it", "portugal|portuguese": "pt",
    "turkije|turkey|türkiye|turkiye|turkish|turk": "tr", "marokko|morocco|maroc|المغرب": "ma", "algerije|algeria|algérie|algerie|الجزائر": "dz", "tunesi[eë]|tunisia|tunisie|تونس": "tn",
    "egypte|egypt|مصر": "eg", "palestin[ae]|palestine|فلسطين": "ps", "syri[aëe]|syria|سوريا": "sy", "libanon|lebanon|liban|لبنان": "lb", "ira[kq]|العراق": "iq", "jordani[eë]|jordan|الأردن": "jo",
    "saudi|السعودية": "sa", "emiraten|emirates|الإمارات": "ae", "qatar|قطر": "qa", "koeweit|kuwait|الكويت": "kw", "jemen|yemen|اليمن": "ye", "arabic|arabisch|arab|arabe|عربي": "arab",
    "koerdisch|kurdish|kurdistan|kurd": "iq-kr", "iran|persian|farsi": "ir", "afghanistan|afghan": "af", "pakistan": "pk", "india|hindi|indian": "in", "polen|poland|polska|polish": "pl",
    "roemeni[eë]|romania|românia": "ro", "bulgarije|bulgaria": "bg", "griekenland|greece|greek": "gr", "albani[eëa]|albania|shqip": "al", "kosovo": "xk", "servi[eë]|serbia|srbija": "rs",
    "bosni[eëa]|bosnia": "ba", "kroati[eë]|croatia|hrvatska": "hr", "sloveni[eëa]|slovenia": "si", "hongarije|hungary": "hu", "tsjechi[eë]|czech": "cz", "slowakije|slovakia": "sk",
    "oekra[iï]ne|ukraine": "ua", "rusland|russia|russian": "ru", "zweden|sweden|sverige|swedish": "se", "noorwegen|norway|norge": "no", "denemarken|denmark|danmark": "dk", "finland": "fi",
    "zwitserland|switzerland|schweiz|suisse": "ch", "oostenrijk|austria|österreich": "at", "ierland|ireland": "ie", "canad[ae]": "ca", "australi[eëa]|australia": "au", "brazili[eë]|brazil|brasil": "br",
    "mexico": "mx", "argentin[aië]+": "ar", "suriname": "sr", "china|chinese": "cn", "japan|japanese": "jp", "korea|korean": "kr", "isra[eë]l": "il", "somali[aë]|somalia": "so", "ethiopi[aë]|ethiopia": "et",
    "ghana": "gh", "nigeria": "ng", "senegal": "sn", "congo": "cd", "luxemburg|luxembourg": "lu"}


def guess(name: str) -> str | None:
    """'NL | Sport' -> 'nl', 'Vlaanderen' -> 'be'. None when it isn't clear."""
    # 1. a code in front, set apart from the rest: "NL:", "|BE|", "[FR]", "UK -", "DE ▎"
    m = re.match(r"^[^\w]*([A-Z]{2,3})(?=$|\s*[^\w\s]|\s*[|:\-])", name)
    if m:
        c = CODES.get(m[1]) or (m[1].lower() if len(m[1]) == 2 and m[1] not in NOT_A_COUNTRY else None)
        if c in all_flags():
            return c
    # 2. the name of one country
    hits = {c for pat, c in NAMES.items() if re.search(rf"(?<!\w)(?:{pat})(?!\w)", name, re.I)}
    return hits.pop() if len(hits) == 1 else None


# For a query with "channels c": the flag a channel shows.
OF_CHANNEL = "COALESCE((SELECT flag FROM group_flags WHERE grp=c.grp),(SELECT flag FROM playlist_parts WHERE id=c.part),(SELECT flag FROM playlists WHERE id=c.playlist_id))"


def folders() -> list[dict]:
    return db.all("SELECT p.id, p.name, p.flag, p.status, (SELECT COUNT(*) FROM channels c WHERE c.playlist_id=p.id) count FROM playlists p ORDER BY p.id")


def categories(folder: int | None = None) -> list[dict]:
    where, args = ("WHERE c.playlist_id=? ", [folder]) if folder else ("", [])
    return db.all("SELECT c.grp name, COUNT(*) count, g.flag FROM channels c LEFT JOIN group_flags g ON g.grp=c.grp "
                  f"{where}GROUP BY c.grp ORDER BY MIN(c.playlist_id*1000000+c.position)", *args)


def put_folder(pid: int, flag: str | None):
    db.run("UPDATE playlists SET flag=? WHERE id=?", flag or None, pid)


def put(name: str, flag: str | None):
    if flag:
        db.run("INSERT INTO group_flags VALUES(?,?) ON CONFLICT(grp) DO UPDATE SET flag=excluded.flag", name, flag)
    else:
        db.run("DELETE FROM group_flags WHERE grp=?", name)


def fill(kind: str) -> int:
    """Give every folder or category without a flag the one its name points to."""
    n = 0
    for f in folders() if kind == "folders" else categories():
        if not f["flag"] and (c := guess(f["name"])):
            put_folder(f["id"], c) if kind == "folders" else put(f["name"], c)
            n += 1
    return n
