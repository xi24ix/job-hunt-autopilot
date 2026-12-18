"""Understand place names in a posting: which countries, regions and cities a location field means (scripts/places.yaml).

resolve('80331 München')          -> countries {'germany'}, cities {'munich'}
resolve('Remote: EMEA')           -> regions {'emea'}, countries {}  (see covers())
covers(resolve('Remote: EMEA'), 'kuwait') -> True
countries('Kuwaiti')              -> {'kuwait'}          (also 'GCC', 'the UAE', 'British', 'EU')
Whole words only: "Romania" does not contain Oman, "Indiana" does not contain India.
"""
import functools, re, unicodedata
from collections import namedtuple
from pathlib import Path

import yaml

FILE = Path(__file__).resolve().with_name('places.yaml')      # next to the code: data/ is in .gitignore
Place = namedtuple('Place', 'countries regions worldwide cities named text')
# countries: everything the text points to; named: countries written out by name; text: what is left after removing
# work-mode words ("" = the field says nothing about a place)
_THE = {'united arab emirates', 'united states', 'united kingdom', 'netherlands', 'philippines', 'eu', 'gcc'}
_MODE_WORDS = re.compile(r'\b(?:fully|100%|remote(?:ly)?|hybrid|on-?site|in-?office|in office|work from home|wfh|telecommute|home[- ]based|'
                         r'home office|flexible|multiple locations|various locations|only|first|friendly|within|based|in|or|and|area|'
                         r'metropolitan|metro|region|greater)\b|[:()\-/,|•·&+]', re.I)


def fold(s):
    """Lowercase without accents: 'München' -> 'munchen', 'Łódź' -> 'lodz'."""
    s = unicodedata.normalize('NFKD', str(s or '').replace('ł', 'l').replace('Ł', 'L').replace('ß', 'ss').replace('ø', 'o'))
    return ''.join(ch for ch in s if not unicodedata.combining(ch)).lower().replace('’', "'")


@functools.lru_cache(maxsize=1)
def _data():
    raw = yaml.safe_load(FILE.read_text(encoding='utf-8'))
    names, cities, people, demonyms = {}, {}, {}, {}
    for key, v in raw['countries'].items():
        v = v or {}
        for n in [key, *(v.get('names') or [])]:
            names[fold(n)] = key
        for n in v.get('areas') or []:
            for x in str(n).split('|'):
                cities[fold(x)] = (key, None)
        for n in v.get('cities') or []:
            alts = [fold(x) for x in str(n).split('|')]
            for x in alts:
                cities[x] = (key, alts[0])
        demonyms[key] = [fold(p) for p in v.get('people') or []]
        for p in demonyms[key]:
            people[p] = key
    groups = {}

    def expand(g, seen=()):
        if g in raw['countries']:
            return {g}
        out = set()
        for x in raw['regions'].get(g) or []:
            if x not in seen:
                out |= expand(x, (*seen, g))
        return out
    for g in raw['regions']:
        groups[g] = frozenset(expand(g))
    region_names = {fold(g): g for g in raw['regions']}
    for g, alts in (raw.get('region_names') or {}).items():
        for a in alts or []:
            if g in groups:
                region_names[fold(a)] = g
    codes = {}
    for k, cs in raw['codes'].items():
        for x in cs:
            codes.setdefault(str(x), set()).add(k)
    return dict(names=names, cities=cities, people=people, demonyms=demonyms, groups=groups, region_names=region_names,
                codes=codes, worldwide=[fold(w) for w in raw['worldwide']], keys=set(raw['countries']))


def _rx(words):
    alt = '|'.join(re.escape(w) for w in sorted(words, key=len, reverse=True))
    return re.compile(r'(?<![a-z0-9])(?:' + alt + r')(?![a-z0-9])')


@functools.lru_cache(maxsize=1)
def _regexes():
    d = _data()
    return {'names': _rx(d['names']), 'cities': _rx(d['cities']), 'regions': _rx(d['region_names']), 'world': _rx(d['worldwide'])}


def group(name):
    """Member countries of a region ('gcc', 'eu', 'emea' ...)."""
    return set(_data()['groups'].get(name, ()))


def demonyms(country):
    """['kuwaiti', 'kuwaitis'] (for the UAE also 'uae': "UAE nationals")."""
    return list(_data()['demonyms'].get(country, ()))


def names_of(country):
    """'united arab emirates' -> ['united arab emirates', 'uae', ...]."""
    return [n for n, k in _data()['names'].items() if k == country]


def all_countries():
    return set(_data()['keys'])


@functools.lru_cache(maxsize=4096)
def resolve(location):
    """What a location field (not a whole description) points to."""
    raw = str(location or '')
    d, rx = _data(), _regexes()
    t = fold(raw)
    t = re.sub(r'\bu\.s\.(?:a\.?)?', 'us ', t)
    t = re.sub(r'\bu\.k\.', 'uk ', t)
    t = re.sub(r'\bu\.a\.e\.?', 'uae ', t)
    world = bool(rx['world'].search(t))
    # country names first, so that "South Africa" is not read as the region Africa
    cities, regions = {}, set()
    # ... unless the name is part of a longer place: "New South Wales", "New Mexico", "North America"
    longer = [(m.span(), None) for m in rx['regions'].finditer(t)] + \
             [(m.span(), d['cities'][m.group(0)][0]) for m in rx['cities'].finditer(t)]
    named, rest = set(), t
    for m in rx['names'].finditer(t):
        k = d['names'][m.group(0)]
        if not any(a <= m.start() and m.end() <= b and b - a > m.end() - m.start() and k != k2 for (a, b), k2 in longer):
            named.add(k)
            rest = rest[:m.start()] + ' ' * (m.end() - m.start()) + rest[m.end():]
    for m in rx['regions'].finditer(rest):
        regions.add(d['region_names'][m.group(0)])
    rest = rx['regions'].sub(' ', rest)
    for m in rx['cities'].finditer(rest):
        k, city = d['cities'][m.group(0)]
        cities.setdefault(k, set())
        if city:
            cities[k].add(city)
    found = set(named)
    if not named:
        found |= set(cities)
        codes = [c for c in re.findall(r'(?:,\s*|\s)([A-Z]{2,3})\b(?!\w)', raw) if c in d['codes']]
        if codes and not (found & d['codes'][codes[-1]]):     # "Cambridge, MA" is not in England
            found = set(d['codes'][codes[-1]])
            cities = {k: v for k, v in cities.items() if k in found}
    city_set = {c for k, cs in cities.items() if k in found for c in cs}
    text = re.sub(r'\s+', ' ', _MODE_WORDS.sub(' ', t)).strip(' .')
    return Place(frozenset(found), frozenset(regions), world, frozenset(city_set), frozenset(named), text)


def covers(place, country):
    """True when the place names the country, a region it belongs to, or the whole world."""
    return place.worldwide or country in place.countries or any(country in group(r) for r in place.regions)


def countries(phrase):
    """Countries named by a short phrase such as 'Kuwaiti', 'GCC', 'the UAE', 'Saudi or Bahraini'. Empty set = none."""
    d = _data()
    t = re.sub(r'\s+', ' ', re.sub(r"[^a-z0-9&' ]+", ' ', re.sub(r'\b(u)\.(s|k)\b\.?(a\b\.?)?', r'\1\2', fold(phrase)))).strip()
    out = set()
    if not t:
        return out
    rx = _regexes()
    for m in rx['names'].finditer(t):
        if m.group(0) == 'us' and t not in ('us', 'the us') and not re.search(r'\bU\.?S\b', str(phrase)):
            continue           # "join us" is not the United States
        out.add(d['names'][m.group(0)])
    t2 = rx['names'].sub(' ', t)
    for m in rx['regions'].finditer(t2):
        out |= group(d['region_names'][m.group(0)])
    t2 = rx['regions'].sub(' ', t2)
    if re.search(r'\barabs?\b', t2) and not out:
        out |= group('arab')
    for m in _people_rx().finditer(t2):
        if m.group(0) in ('us',) or m.group(0) in d['names']:
            continue
        out.add(d['people'][m.group(0)])
    if not out:
        for m in rx['cities'].finditer(t2):
            out.add(d['cities'][m.group(0)][0])
    return out


@functools.lru_cache(maxsize=1)
def _people_rx():
    return _rx(_data()['people'])


def title(country):
    """Display name: 'united arab emirates' -> 'United Arab Emirates'."""
    if country in ('gcc', 'eu', 'emea', 'mena', 'apac'):
        return country.upper()
    return ' '.join(w if w in ('and', 'of') else w.capitalize() for w in country.split())


def the(country):
    """'the United States', 'Kuwait' (for use inside a sentence)."""
    return ('the ' if country in _THE else '') + title(country)


def same_place(a, b):
    """Could two location fields be the same workplace? Unknown or empty never rules it out."""
    A, B = resolve(a), resolve(b)
    if not A.text or not B.text:
        return True
    if A.cities and B.cities:
        return bool(A.cities & B.cities)
    ca, cb = A.countries, B.countries
    if ca and cb:
        return bool(ca & cb)
    if ca or cb or A.regions or B.regions or A.worldwide or B.worldwide:
        if (ca and (B.regions or B.worldwide)) or (cb and (A.regions or A.worldwide)):
            return any(covers(B, x) for x in ca) or any(covers(A, x) for x in cb)
        if not ca and not cb:
            return A.worldwide and B.worldwide or bool(A.regions & B.regions)
    wa, wb = set(re.findall(r'\w+', A.text)), set(re.findall(r'\w+', B.text))
    return bool({w for w in wa & wb if len(w) > 2})


def key(location):
    """Short stable key for exact duplicate matching: the city, else the country/region, else the words themselves."""
    p = resolve(location)
    if p.cities:
        return '+'.join(sorted(p.cities))
    if p.countries:
        return '+'.join(sorted(p.countries))
    if p.regions:
        return '+'.join(sorted(p.regions))
    return 'worldwide' if p.worldwide else p.text
