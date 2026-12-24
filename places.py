"""Works out which countries a listing's locations are in."""
import re
from functools import lru_cache

US, OTHER = "United States", "Other regions"

STATES = dict(p.split(":") for p in (
    "alabama:AL alaska:AK arizona:AZ arkansas:AR california:CA colorado:CO connecticut:CT delaware:DE "
    "florida:FL georgia:GA hawaii:HI idaho:ID illinois:IL indiana:IN iowa:IA kansas:KS kentucky:KY "
    "louisiana:LA maine:ME maryland:MD massachusetts:MA michigan:MI minnesota:MN mississippi:MS "
    "missouri:MO montana:MT nebraska:NE nevada:NV new_hampshire:NH new_jersey:NJ new_mexico:NM "
    "new_york:NY north_carolina:NC north_dakota:ND ohio:OH oklahoma:OK oregon:OR pennsylvania:PA "
    "rhode_island:RI south_carolina:SC south_dakota:SD tennessee:TN texas:TX utah:UT vermont:VT "
    "virginia:VA washington:WA west_virginia:WV wisconsin:WI wyoming:WY").split())

# name: other names | cities that appear without their country
_WORLD = """Canada: can|toronto|vancouver|montreal|montréal|ottawa|calgary|edmonton|mississauga|kitchener|burnaby|quebec|québec|british columbia|alberta|manitoba|saskatchewan|nova scotia|new brunswick|markham|winnipeg
United Kingdom: uk|u.k.|gbr|great britain|england|scotland|wales|northern ireland|london|edinburgh|glasgow|belfast
Ireland: irl|dublin
France: fra|paris|bordeaux|lyon|toulouse|grenoble
Germany: deu|deutschland|berlin|munich|münchen|hamburg|frankfurt|cologne|köln|dusseldorf|düsseldorf|stuttgart
Netherlands: nld|the netherlands|amsterdam|rotterdam|eindhoven|utrecht
Belgium: bel|brussels|antwerp
Luxembourg: 
Switzerland: che|zurich|zürich|geneva|lausanne|basel
Austria: aut|vienna|wien
Italy: ita|milan|milano|rome|turin
Spain: esp|madrid|barcelona
Portugal: prt|lisbon|porto
Poland: pol|warsaw|warszawa|krakow|kraków|wrocław|wroclaw|gdańsk
Denmark: dnk|copenhagen
Sweden: swe|stockholm|gothenburg
Norway: nor|oslo
Finland: fin|helsinki|tampere
Czechia: cze|czech republic|prague|brno
Hungary: hun|budapest
Romania: rou|bucharest
Bulgaria: bgr|sofia
Greece: grc|athens
Ukraine: ukr|kyiv|lviv
Serbia: srb|belgrade
Croatia: hrv|zagreb
Slovakia: svk|bratislava
Slovenia: svn|ljubljana
Latvia: lva|riga
Lithuania: ltu|vilnius
Estonia: est|tallinn
Turkey: tur|türkiye|istanbul
Armenia: arm|yerevan
Israel: isr|tel aviv|haifa
United Arab Emirates: uae|dubai|abu dhabi
Saudi Arabia: sau|riyadh
Qatar: qat|doha
Egypt: egy|cairo
South Africa: zaf|johannesburg|cape town
Nigeria: nga|lagos
Kenya: ken|nairobi
Morocco: mar|casablanca
India: ind|bengaluru|bangalore|hyderabad|mumbai|pune|chennai|gurgaon|gurugram|noida|new delhi|delhi
Pakistan: pak|lahore|karachi|islamabad
Bangladesh: bgd|dhaka
Sri Lanka: lka|colombo
China: chn|shanghai|beijing|shenzhen|guangzhou|hangzhou|suzhou
Hong Kong: hkg
Taiwan: twn|taipei|hsinchu
Japan: jpn|tokyo|osaka|kyoto
South Korea: kor|korea|seoul|pangyo
Singapore: sgp
Malaysia: mys|kuala lumpur|penang
Vietnam: vnm|viet nam|ho chi minh|hồ chí minh|hanoi
Thailand: tha|bangkok
Philippines: phl|manila|makati
Indonesia: idn|jakarta
Australia: aus|sydney|melbourne|brisbane
New Zealand: nzl|nz|auckland
Mexico: mex|mexico city|ciudad de méxico|guadalajara|monterrey
Brazil: bra|brasil|são paulo|sao paulo|rio de janeiro|brasília
Argentina: arg|buenos aires
Chile: chl|santiago
Colombia: col|bogotá|bogota|medellín
Peru: per|lima
Costa Rica: cri
Kazakhstan: kaz|almaty
Other regions: europe|emea|apac|latam|latin america|asia|africa|middle east"""
_NAMES, _CODES, _TOWNS = {}, {}, {}
_COUNTRY_NAMES = ("uk|u.k.|great britain|england|scotland|wales|northern ireland|deutschland|the netherlands|czech republic|türkiye|uae|"
                  "korea|viet nam|brasil|british columbia|alberta|manitoba|saskatchewan|nova scotia|new brunswick|quebec|québec").split("|")
for _line in _WORLD.splitlines():
    _name, _rest = _line.split(":", 1)
    _NAMES[_name.lower()] = _name
    for _a in filter(None, _rest.strip().split("|")):
        # Three-letter codes ("DEU") only count in capitals: "per" and "che" are ordinary words.
        (_CODES if re.fullmatch("[a-z]{3}", _a) and _a != "uae" else _NAMES if _a in _COUNTRY_NAMES or _name == OTHER else _TOWNS)[_a] = _name


def _any(words, flags=re.I):
    return re.compile(r"(?<![\w.])(?:" + "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True)) + r")(?!\w)", flags)


_END = r"(?=\s*(?:$|[,;()\d/|-]))"
_US = re.compile(r"(?i:\bunited states\b|\busa\b|\bu\.s\.)|\bUS\b")
_STATE = re.compile(rf"(?:^|[,(\s-]\s*)(?:{'|'.join(STATES.values())}|DC){_END}")
_STATE_NAME = _any([s.replace("_", " ") for s in STATES] + ["d.c."])
_PROVINCE = re.compile(rf"(?:^|,\s*|\s)(?:ON|BC|AB|QC|MB|SK|NS|NB|PE){_END}|,\s*(?i:ontario)\b")
_NAME, _TOWN = _any(_NAMES), _any(_TOWNS)
_CODE = _any([c.upper() for c in _CODES], 0)
_US_TOWN = _any("""nyc|sf|san francisco|bay area|los angeles|new york city|san jose|san diego|santa clara|palo alto|mountain view|cupertino|
sunnyvale|redwood city|berkeley|long beach|seattle|austin|houston|dallas|chicago|boston|atlanta|miami|denver|philadelphia|pittsburgh|
nashville|indianapolis|cincinnati|columbus|silicon valley|research triangle""".replace("\n", "").split("|"))


@lru_cache(maxsize=20000)
def of(place):
    """Countries named or implied by one location; empty when it doesn't say ("Remote", "3 Locations")."""
    parts = [p.strip() for p in re.split(r"[,;()|/]| - ", place) if p.strip()]
    last = re.sub(r"[\d\s-]+$", "", parts[-1]).lower() if parts else ""
    named = {_NAMES[m.lower()] for m in _NAME.findall(re.sub(r"(?i)new mexico", "", place))}
    named |= {_CODES[m.lower()] for m in _CODE.findall(place)}
    abroad = _NAMES.get(last) or _CODES.get(last if parts and parts[-1].isupper() else "")
    if _US.search(place):
        # "Lebanon, PA, United States" is only the US; "United States, Canada" is both.
        return frozenset({US} | {c for c in named if any(_NAMES.get(p.lower()) == c for p in parts)})
    if abroad:  # "Perth, WA, Australia": WA isn't Washington here
        return frozenset(named | {abroad})
    if re.match(r"CA-(?:ontario|qu[eé]bec|british columbia|alberta)\b", place, re.I):  # country first: "CA-Ontario-Toronto"
        return frozenset({"Canada"})
    if _STATE.search(place) and not (_PROVINCE.search(place) or _TOWN.search(place) and re.search(r",\s*(?:IN|DE|IL|CO|AR)\s*$", place)
                                     and _TOWNS[_TOWN.search(place)[0].lower()] in ("India", "Germany", "Israel", "Colombia", "Argentina")):
        return frozenset({US})
    if named:
        return frozenset(named)
    if _PROVINCE.search(place):
        return frozenset({"Canada"})
    if _STATE_NAME.search(place) or _US_TOWN.search(place):
        return frozenset({US})
    return frozenset(_TOWNS[m.lower()] for m in _TOWN.findall(place))


def countries(locations):
    return sorted(set().union(*map(of, locations)))
