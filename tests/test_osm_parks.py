import json
from pathlib import Path

import pytest

from app.osm_parks import MIN_AREA_M2, candidate, distance_to_park, select

ROOT = Path(__file__).resolve().parent.parent
OUTPUT = ROOT / 'data/public/osm-park-destinations.json'


class FakeVillages:
    """Everything west of 121.6 is Taipei (one village)."""

    def locate(self, lon, lat):
        return {'district': '測試區', 'village': '測試里'} if lon < 121.6 else None


def square(osm_id, lon, lat, size, **tags):
    """A closed square way; size 0.001° is about 100 m × 111 m (≈ 11,000 m²)."""
    ring = [(lon, lat), (lon + size, lat), (lon + size, lat + size), (lon, lat + size), (lon, lat)]
    return {
        'type': 'way',
        'id': osm_id,
        'tags': {'leisure': 'park', **tags},
        'geometry': [{'lon': x, 'lat': y} for x, y in ring],
    }


def test_candidate_rules():
    villages = FakeVillages()
    park, reason = candidate(square(1, 121.5, 25.0, 0.001, name='甲公園'), villages)
    assert reason is None and park['area_m2'] >= MIN_AREA_M2 and park['named']
    assert candidate(square(2, 121.5, 25.0, 0.0002, name='小公園'), villages)[1] == (
        'smaller_than_min_area'
    )
    assert candidate(square(3, 121.5, 25.0, 0.001, name='乙兒童公園'), villages)[1] == (
        'playground_name'
    )
    assert candidate(square(4, 121.5, 25.0, 0.001, access='private'), villages)[1] == (
        'access_private'
    )
    assert candidate(square(5, 121.7, 25.0, 0.001, name='新北公園'), villages)[1] == (
        'outside_taipei'
    )
    pitch = square(6, 121.5, 25.0, 0.001, name='球場')
    pitch['tags']['leisure'] = 'pitch'
    assert candidate(pitch, villages)[1] == 'not_leisure_park'
    node = {'type': 'node', 'id': 7, 'lat': 25.0, 'lon': 121.5, 'tags': {'leisure': 'park'}}
    assert candidate(node, villages)[1] == 'no_polygon'


def test_distance_to_park_is_zero_inside_and_metres_outside():
    park, _ = candidate(square(1, 121.5, 25.0, 0.001, name='甲公園'), FakeVillages())
    assert distance_to_park(park['rings'], 121.5005, 25.0005) == 0
    # 0.001° of longitude north of the park edge is ~100 m of latitude-equivalent; 0.0005° ≈ 55 m
    assert 50 < distance_to_park(park['rings'], 121.5005, 25.0015) < 60


def test_select_drops_registry_parks_and_their_parts():
    named = [
        square(10, 121.50, 25.00, 0.003, name='大公園'),  # contains a registry point
        square(11, 121.5005, 25.0005, 0.001, name='大公園運動區'),  # part of 大公園
        square(12, 121.52, 25.00, 0.001, name='乙公園'),  # adopted in review
        square(13, 121.54, 25.00, 0.001, name='丙公園'),  # same name, registry point near edge
        square(14, 121.56, 25.00, 0.001, name='丁公園'),  # new destination
    ]
    unnamed = [
        square(20, 121.5602, 25.0002, 0.0002),  # inside 丁公園 but under 1,000 m²
        square(21, 121.5601, 25.0001, 0.0008),  # inside 丁公園, ≥ 1,000 m²
        square(22, 121.58, 25.00, 0.001),  # new unnamed destination
    ]
    registry = [
        {'id': 'R1', 'name': '大公園', 'district': '測試區', 'lat': 25.0025, 'lon': 121.5025},
        {'id': 'R2', 'name': '乙公園', 'district': '測試區', 'lat': 25.1, 'lon': 121.4},
        # 丙公園A: same base name, ~278 m north of the edge but ~333 m from the centre, so a
        # centre-distance rule would miss it (the 大安森林公園 case)
        {'id': 'R3', 'name': '丙公園A', 'district': '測試區', 'lat': 25.0035, 'lon': 121.5405},
    ]
    result = select(named, unnamed, registry, {'way/12': 'R2'}, FakeVillages())
    assert [p['osm'] for p in result['named']] == ['way/14']
    assert [p['osm'] for p in result['unnamed']] == ['way/22']
    rules = {d['osm']: (d['registry_id'], d['rule']) for d in result['registry_duplicates']}
    assert rules == {
        'way/10': ('R1', 'registry_point_inside'),
        'way/12': ('R2', 'reviewed_coordinate'),
        'way/13': ('R3', 'same_name_nearby'),
    }
    assert result['excluded']['named:inside_registry_park'] == 1
    assert result['excluded']['unnamed:inside_named_park'] == 1
    assert result['excluded']['unnamed:smaller_than_min_area'] == 1
    assert 'rings' not in result['named'][0]


@pytest.mark.skipif(not OUTPUT.exists(), reason='OSM park destinations not built')
def test_built_destinations_follow_the_rules():
    data = json.loads(OUTPUT.read_text(encoding='utf-8'))
    reviewed = json.loads((ROOT / 'data/public/reviewed-coordinates.json').read_text('utf-8'))
    adopted = {s['osm'] for s in reviewed['sites'] if s['decision'] == 'adopted'}
    parks = data['named'] + data['unnamed']
    assert data['counts']['named'] == len(data['named'])
    assert data['counts']['unnamed'] == len(data['unnamed'])
    assert len({p['id'] for p in parks}) == len(parks)
    for p in parks:
        assert p['area_m2'] >= data['rules']['min_area_m2']
        assert p['osm'] not in adopted
        assert p['named'] == bool(p['name'])
        if p['name']:
            assert not any(w in p['name'] for w in data['rules']['excluded_name_words'])
    # Adopted ids that are not leisure=park (a baseball pitch) never become candidates.
    duplicated = {d['osm'] for d in data['registry_duplicates']}
    assert not duplicated & {p['osm'] for p in parks}
