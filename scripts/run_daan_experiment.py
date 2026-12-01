"""W4: run the A/B/C strategy comparison on 大安區's real walking graph and registry capacity.

Grid: evacuation rate 10/30/50%, app use 10/30/60%, three road states (none; 5% of segments
blocked with 80% reported; the same plus 3% false reports), several seeds. See
``app/daan_experiment.py`` for the model and its assumptions.

Usage::

    python scripts/run_daan_experiment.py --output docs/w4-daan-experiment.json \\
        --csv docs/w4-daan-summary.csv

    # Sensitivity: without SA106-0038 (和平實驗國小, 7,418 of 大安區's 12,264 registry places)
    python scripts/run_daan_experiment.py --exclude SA106-0038 \\
        --output docs/w4-daan-experiment-no-SA106-0038.json \\
        --csv docs/w4-daan-summary-no-SA106-0038.csv
"""

import argparse
import csv
import heapq
import itertools
import json
import random
import sys
import time
from math import inf
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.access import SNAP_LIMIT_M
from app.daan_experiment import (
    ASSUMPTIONS,
    MAX_EXTRA_MINUTES,
    REPORTED_SHARE,
    SUMMARY_METRICS,
    Trees,
    build_reverse,
    run_once,
    summarise,
)
from app.models import Needs
from app.osm_graph import WalkingGraph, edge_allowed
from app.population import STAT_MONTH, bounding_box, read_boundaries
from app.scenarios import destinations

DISTRICT = '大安區'
BUFFER_DEG = 0.005  # about 500 m: keeps border streets in the network
EVACUATION_RATES = (0.1, 0.3, 0.5)
APP_RATES = (0.1, 0.3, 0.6)
ROAD_STATES = {
    'none': (0.0, 0.0),
    'blocked': (0.05, 0.0),
    'blocked_false': (0.05, 0.03),
}
ACCESSIBLE_RATE = 0.1
SEEDS = tuple(range(20261201, 20261206))


def district_box(features):
    boxes = [bounding_box(f['geometry']) for f in features]
    return (
        min(b[0] for b in boxes) - BUFFER_DEG,
        min(b[1] for b in boxes) - BUFFER_DEG,
        max(b[2] for b in boxes) + BUFFER_DEG,
        max(b[3] for b in boxes) + BUFFER_DEG,
    )


def build_network(root, exclude=()):
    graph = WalkingGraph.load(root / 'data/public/walking-graph.json.gz')
    box = district_box(
        [
            f
            for f in read_boundaries(root / f'data/public/population/villages-{STAT_MONTH}.geojson')
            if f['properties']['district'] == DISTRICT
        ]
    )
    reverse, edges = build_reverse(graph, box, Needs())
    in_network = set(reverse) | {u for preds in reverse.values() for u, _, _ in preds}
    catalog = json.loads((root / 'data/public/catalog.json').read_text(encoding='utf-8'))
    shelters, unsnapped = [], []
    for site in destinations(catalog, 'shelter')['usable']:
        if site['district'] != DISTRICT or site['id'] in exclude:
            continue
        near = [
            (gap, node)
            for gap, node in graph.nearest(site['lat'], site['lon'], max_distance=SNAP_LIMIT_M)
            if node in in_network
        ]
        if not near:
            unsnapped.append(site['id'])
            continue
        shelters.append({**site, 'gap': near[0][0], 'node': near[0][1]})
    data = json.loads(
        (root / 'data/public/population' / f'origins-{STAT_MONTH}.json').read_text('utf-8')
    )
    origins = [o for e in data['entries'] if e['district'] == DISTRICT for o in e['origins']]
    missing = [o['node'] for o in origins if o['node'] not in in_network]
    if missing:
        raise SystemExit(f'{len(missing)} start points are outside the network: {missing[:5]}')
    step_free_reverse, _ = build_reverse(graph, box, Needs(mode='wheelchair', confirmed=True))
    return {
        'graph': graph,
        'box': box,
        'edges': edges,
        'shelters': shelters,
        'unsnapped': unsnapped,
        'origins': origins,
        'trees': Trees(reverse, shelters),
        'step_free_trees': Trees(step_free_reverse, shelters),
        'nodes': len(in_network),
    }


def verify(network, samples=40, seed=7):
    """Independent forward Dijkstra on the same sub-network for random (origin, shelter) pairs."""
    graph, box = network['graph'], network['box']

    def inside(n):
        node = graph.nodes[n]
        return box[0] <= node['lon'] <= box[2] and box[1] <= node['lat'] <= box[3]

    rng = random.Random(seed)
    worst = 0.0
    plain = network['trees'].get(frozenset())
    for _ in range(samples):
        origin = rng.choice(network['origins'])['node']
        shelter = rng.choice(network['shelters'])
        dist = {origin: 0.0}
        queue = [(0.0, origin)]
        while queue:
            d, u = heapq.heappop(queue)
            if d > dist[u]:
                continue
            for v, edge in graph.adjacency[u]:
                if inside(u) and inside(v) and edge_allowed(edge, Needs()):
                    if d + edge['length'] < dist.get(v, inf):
                        dist[v] = d + edge['length']
                        heapq.heappush(queue, (dist[v], v))
        forward = dist.get(shelter['node'], inf) + shelter['gap']
        reverse = plain[shelter['id']][0].get(origin, inf)
        worst = max(worst, abs(forward - reverse) if forward < inf else (reverse < inf) * inf)
    return worst


def main():
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--csv', type=Path, required=True)
    parser.add_argument(
        '--exclude', nargs='*', default=[], help='registry IDs to leave out (sensitivity runs)'
    )
    parser.add_argument('--input-root', type=Path, default=root)
    args = parser.parse_args()

    started = time.time()
    network = build_network(args.input_root, set(args.exclude))
    worst = verify(network)
    print(
        f'network: {network["nodes"]} nodes, {len(network["edges"])} edges, '
        f'{len(network["shelters"])} shelters, {len(network["origins"])} start points; '
        f'forward/reverse max difference {worst:.2e} m'
    )
    if worst > 1e-6:
        raise SystemExit('reverse trees disagree with the forward check')

    cases = []
    for evac, app, (road, (blocked, false)) in itertools.product(
        EVACUATION_RATES, APP_RATES, ROAD_STATES.items()
    ):
        params = {
            'evacuation_rate': evac,
            'app_rate': app,
            'blocked_rate': blocked,
            'false_report_rate': false,
            'accessible_rate': ACCESSIBLE_RATE,
        }
        rows = [row for seed in SEEDS for row in run_once(network, params, seed)]
        cases.append({'road_state': road, **params, 'summary': summarise(rows), 'rows': rows})
        print(f'{evac:.0%} app {app:.0%} {road}: {time.time() - started:.0f}s', flush=True)

    shelters = network['shelters']
    report = {
        'description': 'W4：A／B／C 分流策略套用大安區真實 OSM 步行路網與名冊容量',
        'district': DISTRICT,
        'network': {
            'osm_timestamp': network['graph'].meta.get('timestamp'),
            'bbox_with_buffer': [round(v, 6) for v in network['box']],
            'buffer_deg': BUFFER_DEG,
            'nodes': network['nodes'],
            'edges': len(network['edges']),
            'forward_check_max_difference_m': worst,
        },
        'shelters': {
            'excluded': sorted(args.exclude),
            'count': len(shelters),
            'capacity_total': sum(s['capacity'] or 0 for s in shelters),
            'capacity_unknown': [s['id'] for s in shelters if s['capacity'] is None],
            'entrance_verified': sum(s.get('entrance_verified') is True for s in shelters),
            'unsnapped': network['unsnapped'],
            'max_snap_gap_m': round(max(s['gap'] for s in shelters), 1),
        },
        'demand': {
            'stat_month': STAT_MONTH,
            'registered_population': sum(o['population'] for o in network['origins']),
            'start_points': len(network['origins']),
        },
        'grid': {
            'evacuation_rates': list(EVACUATION_RATES),
            'app_rates': list(APP_RATES),
            'road_states': {k: {'blocked_rate': b, 'false_report_rate': f} for k, (b, f) in ROAD_STATES.items()},
            'reported_share_of_true_blockages': REPORTED_SHARE,
            'accessible_rate': ACCESSIBLE_RATE,
            'max_extra_minutes': MAX_EXTRA_MINUTES,
            'seeds': list(SEEDS),
        },
        'assumptions': ASSUMPTIONS,
        'cases': [{k: v for k, v in c.items() if k != 'rows'} for c in cases],
        'rows': [
            {'road_state': c['road_state'], 'evacuation_rate': c['evacuation_rate'],
             'app_rate': c['app_rate'], **r}
            for c in cases
            for r in c['rows']
        ],
    }  # fmt: skip
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=1) + '\n', 'utf-8')

    with args.csv.open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(
            ['evacuation_rate', 'app_rate', 'road_state', 'strategy']
            + [f'{m}_{s}' for m in SUMMARY_METRICS for s in ('mean', 'min', 'max')]
        )
        for c in cases:
            for item in c['summary']:
                values = []
                for m in SUMMARY_METRICS:
                    stat = item[m]
                    values += [round(stat[s], 4) if stat else '' for s in ('mean', 'min', 'max')]
                writer.writerow(
                    [
                        c['evacuation_rate'],
                        c['app_rate'],
                        c['road_state'],
                        item['strategy'],
                        *values,
                    ]
                )
    print(f'done in {time.time() - started:.0f}s')


if __name__ == '__main__':
    main()
