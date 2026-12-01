"""Evacuation card (避難卡) data: the nearest refuge and shelter destinations from one place.

The card is for preparing in peacetime: a person picks home, work or school, and the card lists
the nearest open-ground refuge destinations and the nearest indoor shelters with walking times,
plus official guidance. The page keeps the result on the phone so it opens offline; the server
never stores the location.

Destinations follow ``app/scenarios.py`` (registry sites only: no school grounds or OSM parks,
which are unverified sensitivity cases). Times are one forward Dijkstra on the OSM walking graph
from the nearest graph node, plus the straight-line gaps at both ends, at 1.2 m/s and the slow
0.7 m/s. Nothing here says a site is open, safe or has space.
"""

import math
from datetime import UTC, datetime

from .models import Needs
from .scenarios import SLOW_WALKING_SPEED_MPS, WALKING_SPEED_MPS, destinations

PER_SCENARIO = 3
ORIGIN_SNAP_M = 150
SEARCH_LIMIT_M = 6000  # ~83 minutes at 1.2 m/s; farther destinations are not listed

GUIDANCE = {
    'during_shaking': '趴下、掩護、穩住，就地保護頭頸，不要往外跑。',
    'after_shaking': '搖晃停止後，依官方指示（防災臺北、廣播、119）判斷是否離開建物。',
    'refuge': '需要離開建物時，先到室外空曠處，遠離建物、招牌、玻璃與電線。',
    'shelter': '收容處所由區公所決定是否開設，請依官方公告前往；名冊不代表已開設或有空位。',
}
CONTACTS = [
    {'id': 'fire_ambulance', 'label': '消防、救護', 'number': '119'},
    {'id': 'police', 'label': '警察', 'number': '110'},
]
# Official web links are left out until their addresses are confirmed (2026-11-30: the address
# tried for 防災臺北 could not be loaded, certificate error), so the card never prints a wrong link.
LINKS: list[dict] = []
NOTICES = {
    'walking_estimate': '步行時間依 OpenStreetMap 步行路網估算，不含震後道路受損、擁擠與排隊。',
    'site_coordinates': '場所座標多為場所中心，不是入口；請平時實際走一次確認入口。',
    'planned_capacity': '名冊容量是規劃值，不是即時空位；收容處所開設由區公所決定。',
}
ATTRIBUTION = '場所：臺北市教育局避難收容處所一覽表、公園處防災公園；路網：© OpenStreetMap contributors，ODbL 1.0'


def _minutes(metres: float, speed: float) -> int:
    return max(1, math.ceil(metres / speed / 60))


def nearest_destinations(graph, sites, snap, origin, origin_gap, limit=PER_SCENARIO):
    """Walking distance from ``origin`` to each site; returns the ``limit`` nearest.

    ``snap(site)`` gives ``(gap_m, node)`` or ``None`` for a site with no graph node nearby.
    """
    distances, _ = graph.dijkstra(origin, Needs(), max_distance=SEARCH_LIMIT_M)
    found = []
    for site in sites:
        snapped = snap(site)
        if snapped is None:
            continue
        gap, node = snapped
        if node not in distances:
            continue
        total = origin_gap + distances[node] + gap
        found.append((total, site['id'], site))
    found.sort(key=lambda f: (f[0], f[1]))
    return [
        {
            'id': site['id'],
            'name': site['name'],
            'district': site.get('district'),
            'address': site.get('address'),
            'lat': site['lat'],
            'lon': site['lon'],
            'capacity': site.get('capacity'),
            'distance_m': round(total),
            'minutes': _minutes(total, WALKING_SPEED_MPS),
            'minutes_slow': _minutes(total, SLOW_WALKING_SPEED_MPS),
            'entrance_verified': site.get('entrance_verified') is True,
        }
        for total, _, site in found[:limit]
    ]


def build_card(repository, lat: float, lon: float) -> dict:
    """Card data for one place. Raises ``LookupError`` when the place is off the walking graph."""
    catalog, meta = repository.load()
    graph = repository.graph
    starts = graph.nearest(lat, lon, Needs(), max_distance=ORIGIN_SNAP_M, limit=1)
    if not starts:
        raise LookupError(f'{ORIGIN_SNAP_M} m 內找不到步行路網，請把位置移到住家附近的道路上')
    origin_gap, origin = starts[0]

    def snap(site):
        snaps = repository.snaps(site)
        return snaps[0] if snaps else None

    refuge = destinations(catalog, 'refuge')['usable']
    shelter = destinations(catalog, 'shelter')['usable']
    return {
        'generated_at': datetime.now(UTC).replace(microsecond=0).isoformat(),
        'origin_snap_m': round(origin_gap),
        'speed_mps': WALKING_SPEED_MPS,
        'slow_speed_mps': SLOW_WALKING_SPEED_MPS,
        'search_limit_m': SEARCH_LIMIT_M,
        'refuge': nearest_destinations(graph, refuge, snap, origin, origin_gap),
        'shelter': nearest_destinations(graph, shelter, snap, origin, origin_gap),
        'guidance': GUIDANCE,
        'contacts': CONTACTS,
        'links': LINKS,
        'notices': list(NOTICES.values()),
        'notice_ids': list(NOTICES),
        'catalog_version': meta.get('version'),
        'osm_timestamp': graph.meta.get('timestamp'),
        'attribution': ATTRIBUTION,
    }
