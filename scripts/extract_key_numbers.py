"""從分析輸出擷取週報與情境文件引用的數字。"""

import argparse
import csv
import gzip
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.v1_navigation import _drill_exclusion

ROOT = Path(__file__).resolve().parents[1]

PUBLIC = Path('data/public')
POP = PUBLIC / 'population'
DOCS = Path('docs')
OUTPUT = DOCS / 'key-numbers.json'
DAAN_METRICS = (
    ('general_unassigned_rate', '比例'),
    ('within_capacity_people', '人'),
    ('over_capacity_people', '人'),
    ('danger_exposure_share', '比例'),
    ('mean_minutes', '分鐘'),
    ('p95_minutes', '分鐘'),
    ('paired_extra_minutes', '分鐘'),
    ('accessible_success_rate', '比例'),
)
ACCESS_METRICS = (
    ('share_within_5', '比例'),
    ('share_within_10', '比例'),
    ('share_within_15', '比例'),
    ('mean_minutes', '分鐘'),
    ('median_minutes', '分鐘'),
    ('p95_minutes', '分鐘'),
)


def rate_key(rate):
    return f'{rate:.0%}'.removesuffix('%')


def extract(root):
    entries = []

    def record(key, value, unit, file, source_path, note=''):
        entries.append(
            {
                'key': key,
                'value': value,
                'unit': unit,
                'source_file': file.as_posix(),
                'source_path': source_path,
                'note': note,
            }
        )

    def source(file):
        opener = gzip.open if file.suffix == '.gz' else open
        with opener(root / file, 'rt', encoding='utf-8') as stream:
            document = json.load(stream)

        def add(key, path, unit, note='', transform=None):
            value = document
            for item in path:
                value = value[item]
            location = '/' + '/'.join(
                str(item).replace('~', '~0').replace('/', '~1') for item in path
            )
            record(key, transform(value) if transform else value, unit, file, location, note)

        return document, add

    pop_check_file = DOCS / 'population-check.json'
    population, add = source(pop_check_file)
    add('registered_population', ('registered_population',), '人')
    add('population_65_plus', ('population_65_plus',), '人')
    add('villages', ('villages',), '里')
    add(
        'senior_share',
        ('population_65_plus',),
        '比例',
        '除以同檔 /registered_population。',
        lambda senior: senior / population['registered_population'],
    )
    add(
        'catalog_points_in_other_village',
        ('catalog_join', 'point_in_other_village'),
        '筆',
        '名冊點落在同區其他里。',
        len,
    )
    for scenario, data in population['scenarios'].items():
        add(f'{scenario}_sites', ('scenarios', scenario, 'usable_sites'), '處')
        add(f'{scenario}_capacity', ('scenarios', scenario, 'capacity_total'), '人')
        add(
            f'{scenario}_registry_records',
            ('scenarios', scenario),
            '筆',
            '可用處數加上各排除原因的筆數。',
            lambda case: case['usable_sites'] + sum(case['excluded_by_reason'].values()),
        )
        for reason in data['excluded_by_reason']:
            add(f'{scenario}_{reason}', ('scenarios', scenario, 'excluded_by_reason', reason), '筆')

    village_file = POP / 'villages-2026-10.csv'
    with (root / village_file).open(encoding='utf-8-sig', newline='') as stream:
        villages = list(csv.DictReader(stream))
    daan = [row for row in villages if row['district'] == '大安區']
    record('daan_villages', len(daan), '里', village_file, 'district=大安區', '符合條件的列數。')
    for metric, unit in (('people_per_km2', '人／km²'), ('share_65_plus', '比例')):
        for select in (min, max):
            row = select(villages, key=lambda row: float(row[metric]))
            record(
                f'{metric}_{select.__name__}',
                float(row[metric]),
                unit,
                village_file,
                f'boundary_code={row["boundary_code"]}/{metric}',
                f'{row["district"]}{row["village"]}。',
            )

    reviewed, add = source(PUBLIC / 'reviewed-coordinates.json')
    add('reviewed_adopted', ('summary', 'adopted'), '筆')
    add('reviewed_not_adopted', ('summary', 'not_adopted'), '筆')
    add('reviewed_total', ('sites',), '處', '全部人工審核紀錄。', len)
    adopted = {row['id'] for row in reviewed['sites'] if row['decision'] == 'adopted'}
    registry, add = source(PUBLIC / 'catalog.json')
    added = sum(row['capacity'] or 0 for row in registry if row['id'] in adopted)
    add(
        'reviewed_added_capacity',
        (),
        '人',
        '加總 reviewed-coordinates.json 中 decision=adopted 的名冊 ID 容量。',
        lambda _: added,
    )
    add(
        'sa106_0038_capacity',
        (
            next(index for index, row in enumerate(registry) if row['id'] == 'SA106-0038'),
            'capacity',
        ),
        '人',
        '和平實驗國小名冊列。',
    )
    eligible = [row for row in registry if _drill_exclusion(row) is None]
    add('drill_city_sites', (), '處', '依 /api/v1 演練場所篩選條件計數。', lambda _: len(eligible))
    add(
        'drill_daan_sites',
        (),
        '處',
        '符合演練條件且在大安區的名冊列數。',
        lambda _: sum(row['district'] == '大安區' for row in eligible),
    )
    for scenario in ('refuge', 'refuge_with_school_grounds'):
        value = population['scenarios'][scenario]['usable_sites'] - len(adopted)
        record(
            f'{scenario}_sites_before_w2',
            value,
            '處',
            pop_check_file,
            f'/scenarios/{scenario}/usable_sites',
            '扣除人工審核採用的 W2 座標數。',
        )
    record(
        'refuge_capacity_before_w2',
        population['scenarios']['refuge']['capacity_total'] - added,
        '人',
        pop_check_file,
        '/scenarios/refuge/capacity_total',
        '扣除 W2 採用點位的容量。',
    )

    _, add = source(DOCS / 'public-snapshot-check.json')
    for key in ('shelter', 'park', 'airraid'):
        add(f'catalog_{key}', ('kinds', key), '筆')
    for key, unit in (('catalog_count', '筆'), ('graph_nodes', '節點'), ('graph_edges', '路段')):
        add(key, (key,), unit)
    for key in ('observations', 'matched_catalog_records'):
        add(f'accessibility_{key}', ('accessibility', key), '筆')
    add('catalog_districts', ('district_routes',), '區', '逐區路線檢查的行政區數。', len)
    metadata, add = source(PUBLIC / 'sources.json')
    for key in ('earthquake_records', 'located_earthquake_records'):
        add(key, (key,), '筆')
    add(
        'unlocated_earthquake_records',
        ('earthquake_records',),
        '筆',
        '減去 /located_earthquake_records。',
        lambda total: total - metadata['located_earthquake_records'],
    )

    origins, add = source(POP / 'origins-2026-10.json')
    add('origins', ('origins',), '點')
    add('statistical_area_population', ('statistical_areas', 'population_total'), '人')
    for key in ('areas', 'areas_without_people', 'node_nearby'):
        add(f'statistical_areas_{key}', ('statistical_areas', 'join', key), '區')
    add(
        'statistical_area_populated',
        ('statistical_areas', 'join', 'areas'),
        '區',
        '減去同層 areas_without_people。',
        lambda value: value - origins['statistical_areas']['join']['areas_without_people'],
    )
    _, add = source(POP / 'origins-all-nodes-2026-10.json')
    add('all_node_origins', ('origins',), '點')

    daytime, add = source(POP / 'daytime-mrt-2026-10.json')
    add('mrt_weekdays', ('weekdays_used',), '天', '符合篩選的平日數。', len)
    add('mrt_weekdays_dropped', ('weekdays_dropped',), '天', '剔除的平日數。', len)
    add('mrt_weekday_median', ('rule', 'weekday_median_ridership'), '人次')
    add('mrt_stations', ('stations_total',), '站')
    add('mrt_taipei_stations', ('stations_in_taipei',), '站')
    add('mrt_taipei_net', ('taipei_stations_net_presence',), '人')
    add(
        'mrt_taipei_share',
        ('taipei_stations_net_presence',),
        '比例',
        '除以同檔 /registered_population。',
        lambda n: n / daytime['registered_population'],
    )
    for radius in daytime['variants']:
        add(
            f'mrt_net_{radius}',
            ('variants', radius, 'daytime_sensitivity_population'),
            '人',
            '逐里取整後的日間敏感度人口總數減全市戶籍人口。',
            lambda n: n - daytime['registered_population'],
        )
        add(
            f'mrt_allocated_{radius}',
            ('variants', radius, 'allocated_to_taipei'),
            '人',
            '以分配量加總後取整，與逐里取整後的總數可能不同。',
        )
        add(f'mrt_villages_changed_{radius}', ('variants', radius, 'villages_changed'), '里')
        index = next(
            i
            for i, row in enumerate(daytime['villages'])
            if row['district'] == '萬華區' and row['village'] == '富民里'
        )
        add(
            f'mrt_fumin_{radius}',
            ('villages', index, f'daytime_sensitivity_population_{radius}'),
            '人',
        )
    for index, row in enumerate(daytime['stations']):
        if row['station'] in ('市政府', '松江南京', '南京復興', '北投'):
            add('mrt_net_' + row['station'], ('stations', index, 'mean_net_presence'), '人')

    parks, add = source(PUBLIC / 'osm-park-destinations.json')
    for key in parks['counts']:
        add(f'osm_parks_{key}', ('counts', key), 'm²' if key.endswith('_m2') else '處')
    add(
        'osm_parks_total',
        ('counts',),
        '處',
        '加總具名和未命名的納入數。',
        lambda counts: counts['named'] + counts['unnamed'],
    )

    access, add = source(DOCS / 'w3-access.json')
    for index, case in enumerate(access['results']):
        prefix = f'access_{case["destinations"]}_{case["origins"]}_{case["speed"]}'
        for metric, unit in ACCESS_METRICS:
            add(f'{prefix}_{metric}', ('results', index, 'city', metric), unit)
        if 'daytime_mrt_weighted' in case['city']:
            for metric, unit in ACCESS_METRICS[:3]:
                add(
                    f'{prefix}_mrt_{metric}',
                    ('results', index, 'city', 'daytime_mrt_weighted', metric),
                    unit,
                )
        if case['origins'] == 'statarea' and case['speed'] == 'walking':
            for district in case['districts']:
                add(
                    f'{prefix}_{district}_share_within_15',
                    ('results', index, 'districts', district, 'share_within_15'),
                    '比例',
                )
    for key in ('refuge_with_osm_parks', 'refuge_with_osm_parks_all'):
        add(f'access_{key}_sites', ('destination_sets', key, 'sites'), '處')

    supply, add = source(DOCS / 'w3-supply.json')
    add(
        'shelter_capacity_share',
        ('sites', 'shelter', 'capacity_total'),
        '比例',
        '除以 population-check.json 的全市戶籍人口。',
        lambda n: n / population['registered_population'],
    )
    add('supply_seeds', ('seeds_for_partial_opening',), '組')
    for index, case in enumerate(supply['results']):
        evac, opening = (rate_key(case[k]) for k in ('evacuation_rate', 'opening_rate'))
        prefix = f'supply_{case["scenario"]}_{evac}_{opening}_{case["speed"]}_{case["limit_min"]}'
        for metric in (
            'demand',
            'unplaced',
            'unplaced_share',
            'unplaced_share_min',
            'unplaced_share_max',
            'sites_full',
        ):
            if metric in case:
                unit = (
                    '人'
                    if metric in ('demand', 'unplaced')
                    else ('處' if metric == 'sites_full' else '比例')
                )
                add(f'{prefix}_{metric}', ('results', index, metric), unit)

    daan_capacity = {}
    for variant, suffix in (('daan', ''), ('daan_without', '-no-SA106-0038')):
        result, add = source(DOCS / f'w4-daan-experiment{suffix}.json')
        daan_capacity[variant] = result['shelters']['capacity_total']
        for path, unit in (
            (('shelters', 'count'), '處'),
            (('shelters', 'capacity_total'), '人'),
            (('shelters', 'entrance_verified'), '處'),
            (('network', 'nodes'), '節點'),
            (('network', 'edges'), '路段'),
            (('demand', 'registered_population'), '人'),
            (('demand', 'start_points'), '點'),
        ):
            add(f'{variant}_{path[-1]}', path, unit)
        add(f'{variant}_cases', ('cases',), '組', '情境數。', len)
        add(f'{variant}_seeds', ('grid', 'seeds'), '組', '亂數種子數。', len)
        for evac in result['grid']['evacuation_rates']:
            index = next(
                i for i, row in enumerate(result['rows']) if row['evacuation_rate'] == evac
            )
            add(f'{variant}_demand_{rate_key(evac)}', ('rows', index, 'demand'), '人')
        for index, case in enumerate(result['cases']):
            if case['road_state'] != 'blocked_false':
                continue
            evac, app = (rate_key(case[key]) for key in ('evacuation_rate', 'app_rate'))
            if app != '60' and evac != '10':
                continue
            for j, metrics in enumerate(case['summary']):
                prefix = f'{variant}_{evac}_{app}_{metrics["strategy"]}'
                for metric, unit in DAAN_METRICS:
                    add(f'{prefix}_{metric}', ('cases', index, 'summary', j, metric, 'mean'), unit)
                for bound in ('min', 'max'):
                    add(
                        f'{prefix}_within_capacity_people_{bound}',
                        ('cases', index, 'summary', j, 'within_capacity_people', bound),
                        '人',
                    )
            add(
                f'{variant}_{evac}_{app}_gain_b',
                ('cases', index, 'summary'),
                '人',
                'B 與 A 容量內安置人數的種子平均之差。',
                lambda summary: summary[1]['within_capacity_people']['mean']
                - summary[0]['within_capacity_people']['mean'],
            )

    record(
        'sa106_0038_daan_share',
        (daan_capacity['daan'] - daan_capacity['daan_without']) / daan_capacity['daan'],
        '比例',
        DOCS / 'w4-daan-experiment.json',
        '/shelters/capacity_total',
        '以兩版的容量差除以完整版本的總容量。',
    )

    _, add = source(PUBLIC / 'addresses.json.gz')
    for key in ('raw_rows', 'base_addresses', 'conflicts', 'skipped_number_rows'):
        add(f'addresses_{key}', ('meta', key), '筆')
    add(
        'addresses_checked',
        ('meta', 'district_verification', 'agreement'),
        '筆',
        '加總各區 sampled。',
        lambda districts: sum(row['sampled'] for row in districts.values()),
    )
    add(
        'addresses_check_districts',
        ('meta', 'district_verification', 'agreement'),
        '區',
        '有抽查結果的行政區數。',
        len,
    )
    stations, add = source(PUBLIC / 'osm-stations.json')
    add('card_osm_elements', ('meta', 'element_count'), '個')
    add('card_station_points', ('stations',), '筆', '保留的具名站點數。', len)
    for mode in sorted({row['station'] for row in stations['stations']}):
        add(
            f'card_{mode}_points',
            ('stations',),
            '筆',
            f'站點類型為 {mode}。',
            lambda rows, mode=mode: sum(row['station'] == mode for row in rows),
        )

    return sorted(entries, key=lambda entry: entry['key'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input-root', type=Path, default=ROOT)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    entries = extract(args.input_root)
    args.output.write_text(
        json.dumps(entries, ensure_ascii=False, indent=2) + '\n', encoding='utf-8'
    )
    print(f'{len(entries)} 筆')


if __name__ == '__main__':
    main()
