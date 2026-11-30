import json
from pathlib import Path

import pytest

from app.daan_experiment import (
    MAX_EXTRA_MINUTES,
    Trees,
    assign,
    make_groups,
    road_state,
    run_once,
    tree_to,
)

ROOT = Path(__file__).resolve().parent.parent
REPORT = ROOT / 'docs/w4-daan-experiment.json'

# Toy network (metres; 72 m = 1 minute at 1.2 m/s):
#   O --e1(72)--> N --e2(72)--> S1        O to S1: 2 minutes, via e1, e2
#   O --e3(216)--> S2                     O to S2: 3 minutes, via e3
#   O --e4(72)--> M --e5(720)--> S1       detour to S1: 11 minutes
# All edges are one-way towards the shelters.
EDGES = [('O', 'N', 72, 'e1'), ('N', 'S1', 72, 'e2'), ('O', 'S2', 216, 'e3'),
         ('O', 'M', 72, 'e4'), ('M', 'S1', 720, 'e5')]  # fmt: skip


def reverse():
    rev = {}
    for u, v, length, edge_id in EDGES:
        rev.setdefault(v, []).append((u, length, edge_id))
    return rev


def shelters(cap1=2, cap2=10, verified=False):
    return [
        {'id': 'S1', 'node': 'S1', 'gap': 0.0, 'capacity': cap1, 'entrance_verified': verified},
        {'id': 'S2', 'node': 'S2', 'gap': 0.0, 'capacity': cap2, 'entrance_verified': False},
    ]


def group(gid, size=1, app=False, accessible=False, origin='O'):
    return {'id': gid, 'size': size, 'origin': origin, 'app': app, 'accessible': accessible}


def test_tree_follows_one_way_edges_and_skips_blocked_ones():
    dist, nxt = tree_to(reverse(), 'S1', 5.0)
    assert dist['O'] == 149.0 and nxt['O'] == ('N', 'e1')
    dist, nxt = tree_to(reverse(), 'S1', 0.0, frozenset({'e2'}))
    assert dist['O'] == 792.0 and nxt['O'] == ('M', 'e4')
    dist, _ = tree_to(reverse(), 'O', 0.0)
    assert set(dist) == {'O'}  # nothing walks back against the one-way edges


def test_strategy_a_ignores_capacity_and_b_respects_it():
    s = shelters(cap1=2)
    trees = Trees(reverse(), s)
    groups = [group(i, app=True) for i in range(4)]
    a, load_a = assign(groups, s, trees, 'A', frozenset())
    assert load_a == {'S1': 4, 'S2': 0}
    b, load_b = assign(groups, s, trees, 'B', frozenset())
    # B never goes over capacity; the score also weighs load, as app/routing.py does, so the
    # emptier S2 (one minute farther, within the allowance) is preferred.
    assert load_b['S1'] <= 2 and sum(load_b.values()) == 4 and len(b) == 4


def test_b_leaves_groups_unplaced_rather_than_over_the_allowance():
    s = shelters(cap1=1, cap2=10)
    s[1]['gap'] = (2 + MAX_EXTRA_MINUTES) * 72.0  # S2 now 3 + 7 = 10 minutes away
    trees = Trees(reverse(), s)
    b, load = assign([group(0, app=True), group(1, app=True)], s, trees, 'B', frozenset())
    assert load == {'S1': 1, 'S2': 0} and list(b) == [0]


def test_non_users_are_placed_first_and_as_in_a():
    s = shelters(cap1=2)
    trees = Trees(reverse(), s)
    groups = [group(0, app=True), group(1, size=2)]
    b, load = assign(groups, s, trees, 'B', frozenset())
    assert b[1]['shelter_id'] == 'S1' and not b[1]['managed']
    assert b[0]['shelter_id'] == 'S2'  # S1 already full from the non-user


def test_c_routes_around_reports_and_equals_b_without_them():
    s = shelters(cap1=10)
    trees = Trees(reverse(), s)
    groups = [group(0, app=True)]
    b, _ = assign(groups, s, trees, 'B', frozenset())
    c, _ = assign(groups, s, trees, 'C', frozenset())
    assert b[0]['shelter_id'] == c[0]['shelter_id'] and b[0]['minutes'] == c[0]['minutes']
    c, _ = assign(groups, s, trees, 'C', frozenset({'e2'}))
    assert c[0]['shelter_id'] == 'S2'  # the detour to S1 is 11 minutes, S2 is 3
    assert trees.path_edges(frozenset({'e2'}), 'O', 'S2') == {'e3'}


def test_accessible_groups_need_a_verified_entrance():
    s = shelters()
    trees = Trees(reverse(), s)
    placed, _ = assign([group(0, accessible=True)], s, trees, 'A', frozenset())
    assert placed == {}
    s = shelters(verified=True)
    trees = Trees(reverse(), s)
    placed, _ = assign([group(0, accessible=True)], s, trees, 'A', frozenset(), step_free=trees)
    assert placed[0]['shelter_id'] == 'S1' and placed[0]['step_free']


def test_road_state_and_groups_are_reproducible():
    edges = [f'e{i}' for i in range(2000)]
    first = road_state(edges, 1, 0.05, 0.03)
    assert first == road_state(edges, 1, 0.05, 0.03)
    truth, observed, false = first
    assert 60 < len(truth) < 140
    assert false <= observed and not false & truth
    assert len(observed - false) <= len(truth)
    origins = [{'node': 'O', 'population': 10}, {'node': 'P', 'population': 30}]
    groups = make_groups(origins, 500, 3, 0.1, 0.3)
    assert groups == make_groups(origins, 500, 3, 0.1, 0.3)
    assert sum(g['size'] for g in groups) == 500


def test_run_once_exposure_counts_routes_through_true_blockages():
    s = shelters(cap1=100, cap2=100)
    network = {
        'shelters': s,
        'origins': [{'node': 'O', 'population': 100}],
        'trees': Trees(reverse(), s),
        'step_free_trees': Trees(reverse(), s),
        'edges': ['e2'],  # with blocked_rate 1 the only candidate edge is truly blocked
    }
    params = {
        'evacuation_rate': 0.5,
        'app_rate': 1.0,
        'blocked_rate': 1.0,
        'false_report_rate': 0.0,
        'accessible_rate': 0.0,
    }
    rows = {r['strategy']: r for r in run_once(network, params, seed=11)}
    assert rows['A']['danger_exposure_people'] == 50  # everyone walks through e2 to S1
    # C sees the report (80% chance per edge; this seed reports it) and avoids it.
    if rows['C']['reported_edges']:
        assert rows['C']['danger_exposure_people'] == 0
    assert rows['A']['unassigned_rate'] == 0


@pytest.mark.skipif(not REPORT.exists(), reason='大安 experiment not run')
def test_daan_results_are_consistent():
    data = json.loads(REPORT.read_text(encoding='utf-8'))
    assert data['network']['forward_check_max_difference_m'] < 1e-6
    assert data['shelters']['unsnapped'] == []
    rows = data['rows']
    assert len(rows) == 3 * 3 * 3 * len(data['grid']['seeds']) * 3
    by = {
        (r['road_state'], r['evacuation_rate'], r['app_rate'], r['seed'], r['strategy']): r
        for r in rows
    }
    for (road, evac, app, seed, strategy), r in by.items():
        assert r['demand'] == round(data['demand']['registered_population'] * evac)
        if strategy == 'A':
            # A does not depend on app use, and nobody reachable is left out.
            other = by[(road, evac, 0.1, seed, 'A')]
            assert r['assigned'] == other['assigned']
            assert r['mean_minutes'] == pytest.approx(other['mean_minutes'])
        if road == 'none' and strategy == 'C':
            b = by[(road, evac, app, seed, 'B')]
            assert r['assigned'] == b['assigned'] and r['danger_exposure_people'] == 0
        if data['shelters']['entrance_verified'] == 0:
            assert r['accessible_success_rate'] in (0, None)
        assert r['within_capacity_people'] <= data['shelters']['capacity_total']
        if strategy == 'A':
            assert r['general_unassigned_rate'] == 0  # every start point reaches a shelter
