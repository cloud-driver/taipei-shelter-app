"""網頁避難卡的門牌及地標查詢。僅載入公開資料快照。"""

import gzip
import json
import re
import threading
from collections import defaultdict
from heapq import nsmallest

from .address_index import ADDRESS_SOURCE, BASE_NUMBER, normalize_place_text, normalize_street
from .osm_graph import haversine
from .public_data import DISTRICTS

ATTRIBUTION = {
    'address': ADDRESS_SOURCE,
    'osm': {
        'title': '© OpenStreetMap contributors',
        'license': 'ODbL 1.0',
        'page': 'https://www.openstreetmap.org/copyright',
    },
}
ADDRESS_QUERY = re.compile(
    rf'(.+?)({BASE_NUMBER})號'
    r'(?:(?:[0-9一二三四五六七八九十百零〇兩]*樓|[0-9]+[Ff]|地下[一二三四五六七八九十0-9]*[層樓室]?)'
    r'(?:之[0-9]+)?)?'
)
RESULT_LIMIT = 8
LANDMARK_DUPLICATE_METRES = 300
STATION_PREFIX = re.compile(r'^(?:捷運|輕軌|mrt)', re.IGNORECASE)
STATION_LABELS = {'subway': '捷運', 'light_rail': '輕軌'}


def normalize_query(query: str) -> tuple[str | None, str]:
    text = normalize_place_text(query).removeprefix('臺北市')
    district = next((d for d in DISTRICTS if text.startswith(d)), None)
    if district:
        text = text.removeprefix(district)
    return district, normalize_street(text)


def _station_name(name):
    return STATION_PREFIX.sub('', name).removesuffix('站')


def _number_parts(number):
    main, _, suffix = number.partition('之')
    return int(main), int(suffix or '0')


def _address_item(label, match, district, point):
    village, lat, lon = point
    return {
        'label': label,
        'kind': 'address',
        'match': match,
        'district': district,
        'village': village,
        'lat': lat,
        'lon': lon,
    }


def _address_items(streets, query, district):
    parsed = ADDRESS_QUERY.fullmatch(query)
    if not parsed:
        return []
    street, number = parsed.groups()
    groups = streets.get(street, {})
    if district:
        groups = {district: groups.get(district, {})}

    exact = [
        _address_item(f'{street}{number}號', 'exact', area, numbers[number])
        for area, numbers in sorted(groups.items())
        if number in numbers
    ]
    if exact:
        return exact[:RESULT_LIMIT]

    requested_main, requested_suffix = _number_parts(number)

    def distance(candidate):
        area, candidate_number, _ = candidate
        main, suffix = _number_parts(candidate_number)
        return abs(main - requested_main), abs(suffix - requested_suffix), main, suffix, area

    nearest = nsmallest(
        3,
        ((area, key, point) for area, numbers in groups.items() for key, point in numbers.items()),
        key=distance,
    )
    return [
        _address_item(f'找不到 {number} 號；最接近：{street}{key}號', 'nearest_number', area, point)
        for area, key, point in nearest
    ]


def _landmark_items(places, query, district, villages, limit):
    ranked = []
    seen = defaultdict(list)
    query = query.casefold()
    station_query = _station_name(query)
    # 名冊先於 OSM，同一來源依識別碼排列。
    for key, name, station_name, place in places:
        term, candidate = query, name
        if station_name and station_query:
            term, candidate = station_query, station_name
        if term not in candidate:
            continue
        lat, lon = place['lat'], place['lon']
        area = villages.locate(lon, lat)
        if area is None or (district and area['district'] != district):
            continue
        if any(haversine(lat, lon, *point) <= LANDMARK_DUPLICATE_METRES for point in seen[name]):
            continue
        seen[name].append((lat, lon))
        item = {
            'label': place['name'],
            'kind': 'landmark',
            'match': 'name',
            'district': area['district'],
            'village': area.get('village'),
            'lat': lat,
            'lon': lon,
        }
        rank = 0 if term == candidate else 1 if candidate.startswith(term) else 2
        if station_name and station_query == station_name:
            rank = -1
        ranked.append((rank, len(place['name']), key, item))
    return [item for _, _, _, item in nsmallest(limit, ranked, key=lambda entry: entry[:3])]


class CardPlaces:
    def __init__(self, repository):
        self.repository = repository
        self._lock = threading.Lock()
        self._data = None

    def _load(self):
        with self._lock:
            if self._data is None:
                directory = self.repository.directory
                with gzip.open(directory / 'addresses.json.gz', 'rt', encoding='utf-8') as source:
                    streets = json.load(source)['streets']
                with gzip.open(directory / 'osm-places.json.gz', 'rt', encoding='utf-8') as source:
                    osm_places = json.load(source)
                # 舊版自訂資料目錄仍可查詢門牌及既有地標。
                try:
                    with (directory / 'osm-stations.json').open(encoding='utf-8') as source:
                        stations = json.load(source)['stations']
                except FileNotFoundError:
                    stations = []
                catalog, _ = self.repository.load()
                catalog_places = [(site['id'], site) for site in catalog]
                osm_places = [
                    (f'osm-{site["osm_type"]}-{site["osm_id"]}', site) for site in osm_places
                ]
                station_places = []
                for site in stations:
                    prefix = STATION_LABELS[site['station']]
                    label = f'{prefix}{_station_name(site["name"])}站'
                    station_places.append(
                        (f'station-{site["osm_type"]}-{site["osm_id"]}', {**site, 'name': label})
                    )
                places = (
                    sorted(catalog_places, key=lambda entry: entry[0])
                    + sorted(station_places, key=lambda entry: entry[0])
                    + sorted(osm_places, key=lambda entry: entry[0])
                )
                names = []
                for key, site in places:
                    if (
                        site.get('name')
                        and site.get('lat') is not None
                        and site.get('lon') is not None
                    ):
                        _, name = normalize_query(site['name'])
                        if name:
                            name = name.casefold()
                            station_name = _station_name(name) if site.get('station') else None
                            names.append((key, name, station_name, site))
                self._data = streets, names
            return self._data

    def lookup(self, query, villages):
        district, text = normalize_query(query)
        items = []
        if text:
            streets, places = self._load()
            items = _address_items(streets, text, district)
            remaining = RESULT_LIMIT - len(items)
            if remaining:
                items.extend(_landmark_items(places, text, district, villages, remaining))
        result = {'items': items, 'attribution': ATTRIBUTION}
        if not items:
            result['hint'] = '找不到符合的地址或地標。請確認路段及門牌，或在地圖上選點。'
        return result
