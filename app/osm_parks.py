"""OSM parks outside the registry, for the W3 "OSM park" refuge sensitivity case.

The registry lists only some parks as earthquake refuge space. This case asks how walking access
changes if every sizeable OpenStreetMap park also counted as open ground. It only adds travel
destinations: OSM has no capacity, and nobody has confirmed these parks can serve as refuge
space, so capacity is never added (same rule as the school-grounds case).

Selection rules (decided 2026-11-30, see ``docs/SCENARIOS.md``):

* ``leisure=park`` only, as a closed way or multipolygon relation (points have no area);
* area at least ``MIN_AREA_M2`` (TWD97 projection);
* names containing ``EXCLUDED_NAME_WORDS`` (children's playgrounds) are left out;
* ``access=private`` or ``access=no`` is left out;
* the representative point (inside the polygon, see ``osm_areas.representative_point``) must
  fall in a Taipei village.

A park that is already a registry refuge destination is dropped, so the case adds only new
places: its OSM id was adopted in ``reviewed-coordinates.json``, a registry point lies inside
it, or it has the registry name (without a trailing letter/digit) in the same district and the
registry point is within ``DUPLICATE_RADIUS_M`` of the park edge. Parks whose
point lies inside such a registry park are parts of it and are dropped too. Unnamed parks whose
point lies inside a named OSM park are part of that park and are dropped.
"""

from collections import Counter

from .osm_areas import outer_rings, representative_point
from .population import contains, twd97_tm2
from .scenarios import DUPLICATE_RADIUS_M, base_name

MIN_AREA_M2 = 1000
EXCLUDED_NAME_WORDS = ('兒童', '遊戲')
EXCLUDED_ACCESS = ('private', 'no')


def _inside(rings, lon: float, lat: float) -> bool:
    return any(contains({'type': 'Polygon', 'coordinates': [ring]}, lon, lat) for ring in rings)


def distance_to_park(rings, lon: float, lat: float) -> float:
    """Metres from a point to the nearest park edge (TWD97 plane); 0 when inside."""
    if _inside(rings, lon, lat):
        return 0.0
    px, py = twd97_tm2(lon, lat)
    best = float('inf')
    for ring in rings:
        points = [twd97_tm2(x, y) for x, y in ring]
        for (x1, y1), (x2, y2) in zip(points, points[1:], strict=False):
            dx, dy = x2 - x1, y2 - y1
            span = dx * dx + dy * dy
            t = 0.0 if span == 0 else max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / span))
            best = min(best, ((px - x1 - t * dx) ** 2 + (py - y1 - t * dy) ** 2) ** 0.5)
    return best


def candidate(element: dict, village_index) -> tuple[dict | None, str | None]:
    """Return ``(park, None)`` for an element that passes the rules, else ``(None, reason)``."""
    tags = element.get('tags', {})
    if tags.get('leisure') != 'park':
        return None, 'not_leisure_park'
    rings = outer_rings(element)
    if not rings:
        return None, 'no_polygon'
    area, point, method = representative_point(rings)
    if point is None:
        return None, 'no_inside_point'
    village = village_index.locate(*point)
    if village is None:
        return None, 'outside_taipei'
    if area < MIN_AREA_M2:
        return None, 'smaller_than_min_area'
    name = tags.get('name')
    if name and any(word in name for word in EXCLUDED_NAME_WORDS):
        return None, 'playground_name'
    if tags.get('access') in EXCLUDED_ACCESS:
        return None, 'access_private'
    osm = f'{element["type"]}/{element["id"]}'
    return {
        'id': 'osm-' + osm.replace('/', '-'),
        'osm': osm,
        'name': name,
        'named': bool(name),
        'area_m2': round(area),
        'lat': round(point[1], 7),
        'lon': round(point[0], 7),
        'point_method': method,
        'district': village['district'],
        'village': village['village'],
        'rings': rings,
    }, None


def registry_match(park: dict, registry: list[dict], reviewed_osm: dict) -> tuple[str, str] | None:
    """``(registry id, rule)`` when the park is already a registry refuge destination."""
    if park['osm'] in reviewed_osm:
        return reviewed_osm[park['osm']], 'reviewed_coordinate'
    for site in registry:
        if _inside(park['rings'], site['lon'], site['lat']):
            return site['id'], 'registry_point_inside'
    if park['name']:
        for site in registry:
            if (
                site.get('district') == park['district']
                and base_name(site['name']) == base_name(park['name'])
                and distance_to_park(park['rings'], site['lon'], site['lat']) <= DUPLICATE_RADIUS_M
            ):
                return site['id'], 'same_name_nearby'
    return None


def select(
    named_elements: list[dict],
    unnamed_elements: list[dict],
    registry: list[dict],
    reviewed_osm: dict,
    village_index,
) -> dict:
    """Split OSM parks into new destinations and exclusions with reasons.

    ``registry`` is the usable registry refuge destinations; ``reviewed_osm`` maps an adopted
    OSM id to the registry id it located.
    """
    excluded = Counter()
    kept, duplicates = [], []
    for source, elements in (('named', named_elements), ('unnamed', unnamed_elements)):
        for element in elements:
            if source == 'named' and not element.get('tags', {}).get('name'):
                continue
            if source == 'unnamed' and element.get('tags', {}).get('name'):
                continue
            park, reason = candidate(element, village_index)
            if park is None:
                if reason != 'not_leisure_park':
                    excluded[f'{source}:{reason}'] += 1
                continue
            match = registry_match(park, registry, reviewed_osm)
            if match:
                duplicates.append({'osm': park['osm'], 'name': park['name'], **_pair(match)})
                park['registry'] = match[0]
            kept.append((source, park))

    registry_parks = [p for _, p in kept if p.get('registry')]
    named_rings = [
        rings
        for element in named_elements
        if element.get('tags', {}).get('leisure') == 'park' and element.get('tags', {}).get('name')
        for rings in [outer_rings(element)]
        if rings
    ]
    out = {'named': [], 'unnamed': []}
    for source, park in kept:
        if park.get('registry'):
            excluded[f'{source}:registry_duplicate'] += 1
            continue
        if any(_inside(p['rings'], park['lon'], park['lat']) for p in registry_parks):
            excluded[f'{source}:inside_registry_park'] += 1
            continue
        if source == 'unnamed' and any(
            _inside(rings, park['lon'], park['lat']) for rings in named_rings
        ):
            excluded[f'{source}:inside_named_park'] += 1
            continue
        out[source].append({k: v for k, v in park.items() if k != 'rings'})
    for parks in out.values():
        parks.sort(key=lambda p: (p['district'], p['village'], p['osm']))
    return {
        'named': out['named'],
        'unnamed': out['unnamed'],
        'excluded': dict(sorted(excluded.items())),
        'registry_duplicates': sorted(duplicates, key=lambda d: d['registry_id']),
    }


def _pair(match: tuple[str, str]) -> dict:
    return {'registry_id': match[0], 'rule': match[1]}
