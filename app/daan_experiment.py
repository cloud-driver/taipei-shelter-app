"""W4: the A/B/C shelter-routing strategies on 大安區's real walking graph and registry capacity.

The synthetic drill (``app/simulation.py``) compares three strategies on a 25-node graph. This
module runs the same comparison on real data:

* **Network**: the OSM walking graph cut to 大安區's bounding box plus a buffer, honouring
  one-way footways. Destinations are 大安區's earthquake indoor shelters (``scenarios``
  ``shelter``) with their registry capacity, all assumed open.
* **Demand**: 大安區 registered population × evacuation rate, split into groups of 1–4 people
  at the W2 residential start points (weighted by each point's population). A share of groups
  needs a step-free route; a share uses the app (and follows its advice).
* **Strategies**: A, everyone walks to the nearest shelter; B, app users get the best shelter
  within ``MAX_EXTRA_MINUTES`` of their nearest that still has capacity; C, like B but routes
  around reported road blockages. Non-users always behave as A and are placed first.
* **Roads**: true blockages are a random share of road segments; 80% of them are reported, plus
  false reports on open segments. Only C sees reports; exposure counts people whose route
  crosses a truly blocked segment.

Speed: one reverse Dijkstra per shelter and road state gives every start point's distance and
next step, instead of one search per group. Nothing here is a forecast; see ``ASSUMPTIONS``.
"""

import heapq
import random
import statistics
from collections import defaultdict
from math import inf

from .osm_graph import edge_allowed
from .scenarios import WALKING_SPEED_MPS

STRATEGIES = ('A', 'B', 'C')
MAX_EXTRA_MINUTES = 5
GROUP_SIZES = (1, 4)
REPORTED_SHARE = 0.8
# Ranking for B/C, as in app/routing.py without the risk term (no real risk data): time and load.
SCORE_TIME_WEIGHT = 0.55
SCORE_LOAD_WEIGHT = 0.25
SCORE_TIME_SCALE_MINUTES = 30

ASSUMPTIONS = [
    '路網是 OSM 步行路網（2026-07-15）大安區範圍外加緩衝；目的地是大安區名冊上的震災室內收容處所，全部假設開設，容量用名冊規劃值。',
    '需求是大安區戶籍人口 × 避難比例，以 1–4 人的組為單位，放在 W2 的居住起點（依起點人口加權）；同組不拆開。',
    'A：每個人走到最近的收容處所，不管容量。B：使用 App 的人改去「比最近多走 5 分鐘以內、還有容量」的處所。C：同 B，再避開收到的道路阻斷回報。沒用 App 的人一律照 A，而且先排入。',
    '道路阻斷是隨機抽樣的路段（不是依建物或地質），其中 80% 被回報，另有錯誤回報；只有 C 看得到回報。危險暴露 = 路線經過真實阻斷路段的人數。',
    '需要無障礙路線的組：名冊沒有任何大安區收容處所的入口查核過，依「未知不當成可用」，這些組在三種策略下都無法安置。',
    '沒有排隊、人流、通知延遲、路況隨時間變化或區外居民使用大安區場所；範圍是多個亂數種子的最小值到最大值，不是信賴區間。',
]


def _inside(box, node):
    west, south, east, north = box
    return west <= node['lon'] <= east and south <= node['lat'] <= north


def build_reverse(graph, box, needs):
    """Reverse adjacency (node → [(predecessor, metres, edge id)]) of allowed edges in ``box``."""
    reverse = defaultdict(list)
    edges = set()
    for u, neighbours in graph.adjacency.items():
        if not _inside(box, graph.nodes[u]):
            continue
        for v, edge in neighbours:
            if _inside(box, graph.nodes[v]) and edge_allowed(edge, needs):
                reverse[v].append((u, edge['length'], edge['id']))
                edges.add(edge['id'])
    return dict(reverse), sorted(edges)


def tree_to(reverse, target, gap, blocked=frozenset()):
    """Distances to ``target`` (plus the snap ``gap``) and each node's next step towards it."""
    dist = {target: gap}
    nxt = {}
    queue = [(gap, target)]
    while queue:
        d, v = heapq.heappop(queue)
        if d > dist[v]:
            continue
        for u, length, edge_id in reverse.get(v, ()):
            if edge_id in blocked:
                continue
            nd = d + length
            if nd < dist.get(u, inf):
                dist[u] = nd
                nxt[u] = (v, edge_id)
                heapq.heappush(queue, (nd, u))
    return dist, nxt


class Trees:
    """Per-road-state shortest-path trees to every shelter, built on first use."""

    def __init__(self, reverse, shelters):
        self.reverse = reverse
        self.shelters = shelters
        self._cache = {}
        self._paths = {}

    def get(self, blocked: frozenset):
        if blocked not in self._cache:
            self._cache[blocked] = {
                s['id']: tree_to(self.reverse, s['node'], s['gap'], blocked) for s in self.shelters
            }
        return self._cache[blocked]

    def path_edges(self, blocked, origin, shelter_id):
        key = (blocked, origin, shelter_id)
        if key not in self._paths:
            _, nxt = self.get(blocked)[shelter_id]
            edges, node = [], origin
            while node in nxt:
                node, edge_id = nxt[node]
                edges.append(edge_id)
            self._paths[key] = frozenset(edges)
        return self._paths[key]


def percentile(values, q=0.95):
    if not values:
        return None
    ordered = sorted(values)
    k = (len(ordered) - 1) * q
    lo = int(k)
    hi = min(lo + 1, len(ordered) - 1)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (k - lo)


def road_state(edges, seed, blocked_rate, false_rate):
    """True blockages and the reports C sees; depends only on the seed and the two rates."""
    rng = random.Random(f'roads-{seed}-{blocked_rate}-{false_rate}')
    truth = frozenset(e for e in edges if rng.random() < blocked_rate)
    reported = {e for e in sorted(truth) if rng.random() < REPORTED_SHARE}
    false = {e for e in edges if e not in truth and rng.random() < false_rate}
    return truth, frozenset(reported | false), frozenset(false)


def make_groups(origins, demand, seed, accessible_rate, app_rate):
    rng = random.Random(f'groups-{seed}')
    nodes = [o['node'] for o in origins]
    weights = [o['population'] for o in origins]
    groups, remaining = [], demand
    while remaining > 0:
        size = min(rng.randint(*GROUP_SIZES), remaining)
        groups.append(
            {
                'id': len(groups),
                'size': size,
                'origin': rng.choices(nodes, weights)[0],
                'accessible': rng.random() < accessible_rate,
                'app': rng.random() < app_rate,
            }
        )
        remaining -= size
    return groups


def assign(groups, shelters, trees, strategy, observed, speed=WALKING_SPEED_MPS, step_free=None):
    """Place groups for one strategy; returns ``(assignments, load)``.

    ``step_free`` are the trees on the step-free graph, used for groups that need one; they are
    only built when some shelter has a verified entrance.
    """
    plain = trees.get(frozenset())
    avoiding = trees.get(observed) if strategy == 'C' else plain
    load = {s['id']: 0 for s in shelters}
    capacity = {s['id']: s['capacity'] for s in shelters}
    accessible_ok = {s['id'] for s in shelters if s.get('entrance_verified') is True}
    assignments = {}
    for group in [g for g in groups if not g['app']] + [g for g in groups if g['app']]:
        managed = group['app'] and strategy != 'A'
        state = avoiding if managed else plain
        uses_step_free = group['accessible'] and bool(accessible_ok)
        if uses_step_free:
            state = step_free.get(observed if (managed and strategy == 'C') else frozenset())
        options = []
        for s in shelters:
            if group['accessible'] and s['id'] not in accessible_ok:
                continue
            dist = state[s['id']][0].get(group['origin'])
            if dist is not None:
                options.append((dist / speed / 60, s['id']))
        if not options:
            continue
        if not managed:
            minutes, sid = min(options)
        else:
            shortest = min(m for m, _ in options)
            fits = [
                (m, sid)
                for m, sid in options
                if m <= shortest + MAX_EXTRA_MINUTES + 1e-9
                and capacity[sid] is not None
                and load[sid] + group['size'] <= capacity[sid]
            ]
            if not fits:
                continue
            minutes, sid = min(
                fits,
                key=lambda f: (
                    SCORE_TIME_WEIGHT * f[0] / SCORE_TIME_SCALE_MINUTES
                    + SCORE_LOAD_WEIGHT * (load[f[1]] + group['size']) / capacity[f[1]],
                    f[0],
                    f[1],
                ),
            )
        load[sid] += group['size']
        assignments[group['id']] = {
            'shelter_id': sid,
            'minutes': minutes,
            'size': group['size'],
            'accessible': group['accessible'],
            'managed': managed,
            'blocked_key': observed if (managed and strategy == 'C') else frozenset(),
            'origin': group['origin'],
            'step_free': uses_step_free,
        }
    return assignments, load


def run_once(network, params, seed):
    """All three strategies for one seed; returns one row per strategy."""
    shelters, origins, trees, edges = (
        network['shelters'],
        network['origins'],
        network['trees'],
        network['edges'],
    )
    population = sum(o['population'] for o in origins)
    demand = round(population * params['evacuation_rate'])
    truth, observed, false = road_state(
        edges, seed, params['blocked_rate'], params['false_report_rate']
    )
    groups = make_groups(origins, demand, seed, params['accessible_rate'], params['app_rate'])
    accessible_demand = sum(g['size'] for g in groups if g['accessible'])
    rows, per_strategy = [], {}
    for strategy in STRATEGIES:
        assignments, load = assign(
            groups, shelters, trees, strategy, observed, step_free=network.get('step_free_trees')
        )
        per_strategy[strategy] = assignments
        assigned = sum(a['size'] for a in assignments.values())
        times = [a['minutes'] for a in assignments.values() for _ in range(a['size'])]
        exposure = sum(
            a['size']
            for a in assignments.values()
            if (network['step_free_trees'] if a['step_free'] else trees).path_edges(
                a['blocked_key'], a['origin'], a['shelter_id']
            )
            & truth
        )
        over = {
            s['id']: load[s['id']] - s['capacity']
            for s in shelters
            if s['capacity'] is not None and load[s['id']] > s['capacity']
        }
        accessible_assigned = sum(a['size'] for a in assignments.values() if a['accessible'])
        general_demand = demand - accessible_demand
        general_assigned = assigned - accessible_assigned
        within = sum(
            min(load[s['id']], s['capacity']) for s in shelters if s['capacity'] is not None
        )
        rows.append(
            {
                'strategy': strategy,
                'seed': seed,
                'demand': demand,
                'groups': len(groups),
                'assigned': assigned,
                'unassigned_rate': (demand - assigned) / demand if demand else None,
                'over_capacity_people': sum(over.values()),
                'overloaded_shelters': len(over),
                'general_unassigned_rate': (general_demand - general_assigned) / general_demand
                if general_demand
                else None,
                'within_capacity_people': within,
                'danger_exposure_people': exposure,
                'danger_exposure_share': exposure / assigned if assigned else None,
                'mean_minutes': statistics.mean(times) if times else None,
                'p95_minutes': percentile(times),
                'accessible_demand': accessible_demand,
                'accessible_success_rate': accessible_assigned / accessible_demand
                if accessible_demand
                else None,
                'true_blocked_edges': len(truth),
                'reported_edges': len(observed),
                'false_report_edges': len(false),
            }
        )
    common = set.intersection(*(set(a) for a in per_strategy.values()))
    for row in rows:
        mine, base = per_strategy[row['strategy']], per_strategy['A']
        paired = [mine[g]['minutes'] for g in common for _ in range(mine[g]['size'])]
        extra = [
            mine[g]['minutes'] - base[g]['minutes'] for g in common for _ in range(mine[g]['size'])
        ]
        row['common_people'] = len(paired)
        row['paired_mean_minutes'] = statistics.mean(paired) if paired else None
        row['paired_p95_minutes'] = percentile(paired)
        row['paired_extra_minutes'] = statistics.mean(extra) if extra else None
    return rows


SUMMARY_METRICS = (
    'unassigned_rate',
    'general_unassigned_rate',
    'within_capacity_people',
    'danger_exposure_share',
    'over_capacity_people',
    'overloaded_shelters',
    'danger_exposure_people',
    'mean_minutes',
    'p95_minutes',
    'paired_mean_minutes',
    'paired_p95_minutes',
    'paired_extra_minutes',
    'accessible_success_rate',
)


def summarise(rows):
    """Mean, min and max over seeds of each metric, per strategy."""
    out = []
    for strategy in STRATEGIES:
        same = [r for r in rows if r['strategy'] == strategy]
        item = {'strategy': strategy, 'seeds': len(same)}
        for key in SUMMARY_METRICS:
            values = [r[key] for r in same if r[key] is not None]
            item[key] = (
                {
                    'mean': statistics.mean(values),
                    'min': min(values),
                    'max': max(values),
                }
                if values
                else None
            )
        out.append(item)
    return out
