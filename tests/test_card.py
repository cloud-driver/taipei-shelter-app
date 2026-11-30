from collections import defaultdict

from conftest import account

from app.card import nearest_destinations

# A point in 大安區 (和平東路二段附近) on the real walking graph.
DAAN = {'lat': 25.0262, 'lon': 121.5434}


class LineGraph:
    """A — B — C, 100 m apart, both directions."""

    def __init__(self):
        self.adjacency = defaultdict(list)
        for a, b in (('A', 'B'), ('B', 'C')):
            edge = {'id': a + b, 'length': 100, 'stairs': False}
            self.adjacency[a].append((b, edge))
            self.adjacency[b].append((a, edge))

    def dijkstra(self, origin, needs, max_distance=30000):
        dist = {'A': 0, 'B': 100, 'C': 200}
        return {k: v for k, v in dist.items() if v <= max_distance}, {}


def site(sid, node, gap):
    return {'id': sid, 'name': sid, 'lat': 25.0, 'lon': 121.5, 'node': node, 'gap': gap}


def test_nearest_destinations_adds_both_gaps_and_rounds_minutes_up():
    sites = [site('far', 'C', 0), site('near', 'B', 10), site('off', None, 0)]

    def snap(s):
        return (s['gap'], s['node']) if s['node'] else None

    found = nearest_destinations(LineGraph(), sites, snap, 'A', origin_gap=5, limit=5)
    assert [f['id'] for f in found] == ['near', 'far']
    assert found[0]['distance_m'] == 115  # 5 + 100 + 10
    assert found[0]['minutes'] == 2  # 115 m at 1.2 m/s is 1.6 minutes, shown as 2
    assert found[0]['minutes_slow'] == 3  # 0.7 m/s: 2.7 minutes
    assert found[0]['entrance_verified'] is False


def test_nearest_destinations_respects_the_limit():
    sites = [site('b', 'B', 0), site('c', 'C', 0)]
    found = nearest_destinations(LineGraph(), sites, lambda s: (0, s['node']), 'A', 0, limit=1)
    assert [f['id'] for f in found] == ['b']


def test_card_needs_an_account_not_a_guest(client, guest):
    assert client.post('/api/card', json=DAAN).status_code == 401
    response = client.post('/api/card', json=DAAN, headers=guest)
    assert response.status_code == 401
    assert '登入' in response.json()['detail']['message']


def test_card_rejects_places_outside_taipei(client):
    headers = account(client)
    # 板橋 (New Taipei), inside the coordinate box but outside the city boundary.
    response = client.post('/api/card', json={'lat': 25.0143, 'lon': 121.4672}, headers=headers)
    assert response.status_code == 422
    assert response.json()['detail']['error'] == 'OUTSIDE_TAIPEI'


def test_card_lists_registry_destinations_nearest_first(client):
    headers = account(client)
    response = client.post('/api/card', json=DAAN, headers=headers)
    assert response.status_code == 200, response.text
    card = response.json()
    assert 1 <= len(card['refuge']) <= 3 and len(card['shelter']) == 3
    for group in ('refuge', 'shelter'):
        distances = [d['distance_m'] for d in card[group]]
        assert distances == sorted(distances)
        for d in card[group]:
            assert d['minutes'] <= d['minutes_slow']
            assert not d['id'].startswith('osm-')  # OSM parks are a sensitivity case only
    assert {c['number'] for c in card['contacts']} == {'119', '110'}
    assert card['catalog_version'] and card['osm_timestamp']
    # The server echoes nothing that identifies the place itself.
    assert 'lat' not in card and 'lon' not in card


def test_card_translation_ids_preserve_original_text(client):
    card = client.post('/api/card', json=DAAN, headers=account(client)).json()
    assert dict(zip(card['notice_ids'], card['notices'], strict=True)) == {
        'walking_estimate': '步行時間依 OpenStreetMap 步行路網估算，不含震後道路受損、擁擠與排隊。',
        'site_coordinates': '場所座標多為場所中心，不是入口；請平時實際走一次確認入口。',
        'planned_capacity': '名冊容量是規劃值，不是即時空位；收容處所開設由區公所決定。',
    }
    assert card['contacts'] == [
        {'id': 'fire_ambulance', 'label': '消防、救護', 'number': '119'},
        {'id': 'police', 'label': '警察', 'number': '110'},
    ]


def test_card_page_is_cached_for_offline_use(client):
    page = client.get('/card')
    assert page.status_code == 200 and 'card.js' in page.text
    assert page.text.index('/static/card-i18n.js') < page.text.index('/static/card.js')
    worker = client.get('/sw.js').text
    for path in ("'/card'", "'/static/card.js'", "'/static/card.css'"):
        assert path in worker
    assert "'/static/card-i18n.js'" in worker
