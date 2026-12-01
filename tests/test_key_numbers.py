import json
from pathlib import Path

from scripts.extract_key_numbers import extract

ROOT = Path(__file__).resolve().parents[1]
W1, W2, W3, W4, W5, W6 = (f'docs/weekly/W{week}.md' for week in range(1, 7))
SCENARIOS = 'docs/SCENARIOS.md'
LIMITS = 'docs/LIMITATIONS.md'
REVIEW = 'docs/W2-park-review.md'


REFERENCES = (
    ('README.md', '419筆', 'catalog_shelter', '{:.0f}筆'),
    ('README.md', '13筆', 'catalog_park', '{:.0f}筆'),
    ('README.md', '22443筆', 'catalog_airraid', '{:.0f}筆'),
    ('README.md', '12行政區', 'catalog_districts', '{:.0f}行政區'),
    ('README.md', '321筆', 'earthquake_records', '{:.0f}筆'),
    ('README.md', '311筆', 'located_earthquake_records', '{:.0f}筆'),
    ('README.md', '21筆', 'reviewed_adopted', '{:.0f}筆'),
    ('README.md', '10筆', 'unlocated_earthquake_records', '{:.0f}筆'),
    ('README.md', '161478節點', 'graph_nodes', '{:.0f}節點'),
    ('README.md', '221520路段', 'graph_edges', '{:.0f}路段'),
    ('README.md', '73筆', 'accessibility_observations', '{:.0f}筆'),
    ('README.md', '13筆匹配', 'accessibility_matched_catalog_records', '{:.0f}筆匹配'),
    (W1, '456 里', 'villages', '{:.0f} 里'),
    (W1, '2,418,066 人', 'registered_population', '{:,.0f} 人'),
    (W1, '603,311 人', 'population_65_plus', '{:,.0f} 人'),
    (W1, '24.95%', 'senior_share', '{:.2%}'),
    (W1, '53 里', 'daan_villages', '{:.0f} 里'),
    (W1, '279,535 人', 'daan_registered_population', '{:,.0f} 人'),
    (W1, '101,000 人／km²', 'people_per_km2_max', lambda value: f'{round(value, -3):,.0f} 人／km²'),
    (W1, '50 人／km²', 'people_per_km2_min', '{:,.0f} 人／km²'),
    (W1, '36.5%', 'share_65_plus_max', '{:.1%}'),
    (W1, '15.3%', 'share_65_plus_min', '{:.1%}'),
    (W1, '19 處', 'refuge_sites_before_w2', '{:.0f} 處'),
    (W1, '257 處', 'refuge_with_school_grounds_sites_before_w2', '{:.0f} 處'),
    (W1, '60,672 人', 'shelter_capacity', '{:,.0f} 人'),
    (W2, '19 處', 'refuge_sites_before_w2', '{:.0f} 處'),
    (W2, '117,798 人', 'refuge_capacity_before_w2', '{:,.0f} 人'),
    (W2, '23 處', 'reviewed_total', '{:.0f} 處'),
    (W2, '採用 21 處', 'reviewed_adopted', '採用 {:.0f} 處'),
    (W2, '不採用 2 處', 'reviewed_not_adopted', '不採用 {:.0f} 處'),
    (W2, '40 處', 'refuge_sites', '{:.0f} 處'),
    (W2, '153,961 人', 'refuge_capacity', '{:,.0f} 人'),
    (W2, '36,163 人', 'reviewed_added_capacity', '{:,.0f} 人'),
    (W2, '7,356 點', 'origins', '{:,.0f} 點'),
    (W2, '4,560 點', 'all_node_origins', '{:,.0f} 點'),
    (W2, '19 天', 'mrt_weekdays', '{:.0f} 天'),
    (W2, '74 站', 'mrt_taipei_stations', '{:.0f} 站'),
    (W2, '123 站', 'mrt_stations', '{:.0f} 站'),
    (W2, '2,347,664 人次', 'mrt_weekday_median', '{:,.0f} 人次'),
    (W2, '剔除 3 個', 'mrt_weekdays_dropped', '剔除 {:.0f} 個'),
    (W2, '+251,526 人', 'mrt_taipei_net', '{:+,.0f} 人'),
    (W2, '10.4%', 'mrt_taipei_share', '{:.1%}'),
    (W2, '+250,078 人', 'mrt_net_500', '{:+,.0f} 人'),
    (W2, '+248,012 人', 'mrt_net_800', '{:+,.0f} 人'),
    (W2, '3,877 人', 'mrt_fumin_500', '{:,.0f} 人'),
    (W2, '+25,745', 'mrt_net_市政府', '{:+,.0f}'),
    (W2, '+22,043', 'mrt_net_松江南京', '{:+,.0f}'),
    (W2, '+20,178', 'mrt_net_南京復興', '{:+,.0f}'),
    (W2, '−4,687', 'mrt_net_北投', lambda value: f'−{-value:,.0f}'),
    (W3, '255 處', 'shelter_sites', '{:.0f} 處'),
    (W3, '60,672 人', 'shelter_capacity', '{:,.0f} 人'),
    (W3, '2.5%', 'shelter_capacity_share', '{:.1%}'),
    (W3, '40 處', 'refuge_sites', '{:.0f} 處'),
    (W3, '153,961 人', 'refuge_capacity', '{:,.0f} 人'),
    (W3, '610 處', 'osm_parks_named', '{:.0f} 處'),
    (W3, '114 處', 'osm_parks_unnamed', '{:.0f} 處'),
    (W3, '724 處', 'osm_parks_total', '{:.0f} 處'),
    (W3, '11.50 km²', 'osm_parks_named_area_m2', lambda value: f'{value / 1_000_000:.2f} km²'),
    (W3, '0.40 km²', 'osm_parks_unnamed_area_m2', lambda value: f'{value / 1_000_000:.2f} km²'),
    (W3, '650 處', 'access_refuge_with_osm_parks_sites', '{:.0f} 處'),
    (W3, '764 處', 'access_refuge_with_osm_parks_all_sites', '{:.0f} 處'),
    (W3, '7,672 區', 'statistical_areas_areas', '{:,.0f} 區'),
    (W3, '2,490,646 人', 'statistical_area_population', '{:,.0f} 人'),
    (W3, '150 區', 'statistical_areas_areas_without_people', '{:.0f} 區'),
    (W3, '574 區', 'statistical_areas_node_nearby', '{:.0f} 區'),
    (W3, '7,522 區', 'statistical_area_populated', '{:,.0f} 區'),
    (W3, '7,356 個起點', 'origins', '{:,.0f} 個起點'),
    (W3, '20 組', 'supply_seeds', '{:.0f} 組'),
    (W4, '26,712 節點', 'daan_nodes', '{:,.0f} 節點'),
    (W4, '38,031 路段', 'daan_edges', '{:,.0f} 路段'),
    (W4, '25 處', 'daan_count', '{:.0f} 處'),
    (W4, '12,264 人', 'daan_capacity_total', '{:,.0f} 人'),
    (W4, '0 處', 'daan_entrance_verified', '{:.0f} 處'),
    (W4, '279,535 人', 'daan_registered_population', '{:,.0f} 人'),
    (W4, '863 個居住起點', 'daan_start_points', '{:.0f} 個居住起點'),
    (W4, '27,954', 'daan_demand_10', '{:,.0f}'),
    (W4, '83,860', 'daan_demand_30', '{:,.0f}'),
    (W4, '139,768', 'daan_demand_50', '{:,.0f}'),
    (W4, '27 種組合', 'daan_cases', '{:.0f} 種組合'),
    (W4, '7,418 人', 'sa106_0038_capacity', '{:,.0f} 人'),
    (W4, '60%', 'sa106_0038_daan_share', '{:.0%}'),
    (W4, '其他 24 處', 'daan_without_count', '其他 {:.0f} 處'),
    (W4, '4,846 人', 'daan_without_capacity_total', '{:,.0f} 人'),
    (W4, '1,601', 'daan_10_60_gain_b', '{:,.0f}'),
    (W4, '5,942 人', 'daan_50_60_gain_b', '{:,.0f} 人'),
    (W4, '539', 'daan_without_10_60_gain_b', '{:,.0f}'),
    (W4, '773 人', 'daan_without_50_60_gain_b', '{:,.0f} 人'),
    (W5, '1,158,179 筆', 'addresses_raw_rows', '{:,.0f} 筆'),
    (W5, '251,735 筆', 'addresses_base_addresses', '{:,.0f} 筆'),
    (W5, '3,633 筆', 'addresses_skipped_number_rows', '{:,.0f} 筆'),
    (W5, '275 筆', 'addresses_conflicts', '{:,.0f} 筆'),
    (W5, '11,939 筆', 'addresses_checked', '{:,.0f} 筆'),
    (W5, '12 區', 'addresses_check_districts', '{:.0f} 區'),
    (W5, '168 個物件', 'card_osm_elements', '{:.0f} 個物件'),
    (W5, '167 筆具名站點', 'card_station_points', '{:.0f} 筆具名站點'),
    (W5, '捷運 144', 'card_subway_points', '捷運 {:.0f}'),
    (W5, '輕軌 23', 'card_light_rail_points', '輕軌 {:.0f}'),
    (W6, '307 處', 'drill_city_sites', '{:.0f} 處'),
    (W6, '27 處', 'drill_daan_sites', '{:.0f} 處'),
    (SCENARIOS, '56 筆', 'refuge_registry_records', '{:.0f} 筆'),
    (SCENARIOS, '265 筆', 'shelter_registry_records', '{:.0f} 筆'),
    (SCENARIOS, '40 處', 'refuge_sites', '{:.0f} 處'),
    (SCENARIOS, '255 處', 'shelter_sites', '{:.0f} 處'),
    (SCENARIOS, '278 處', 'refuge_with_school_grounds_sites', '{:.0f} 處'),
    (SCENARIOS, '153,961 人', 'refuge_capacity', '{:,.0f} 人'),
    (SCENARIOS, '60,672 人', 'shelter_capacity', '{:,.0f} 人'),
    (SCENARIOS, '2,418,066 人', 'registered_population', '{:,.0f} 人'),
    (SCENARIOS, '603,311 人', 'population_65_plus', '{:,.0f} 人'),
    (SCENARIOS, '24.95%', 'senior_share', '{:.2%}'),
    (SCENARIOS, '+250,078 人', 'mrt_net_500', '{:+,.0f} 人'),
    (
        SCENARIOS,
        '可達 98.9%',
        'access_refuge_with_osm_parks_statarea_walking_share_within_15',
        '可達 {:.1%}',
    ),
    (
        SCENARIOS,
        '764 處，98.9%',
        'access_refuge_with_osm_parks_all_statarea_walking_share_within_15',
        '764 處，{:.1%}',
    ),
    (LIMITS, '19 處', 'refuge_sites_before_w2', '{:.0f} 處'),
    (LIMITS, '117,798 人', 'refuge_capacity_before_w2', '{:,.0f} 人'),
    (LIMITS, '7,418 人', 'sa106_0038_capacity', '{:,.0f} 人'),
    (LIMITS, '12,264 人', 'daan_capacity_total', '{:,.0f} 人'),
    (LIMITS, '73 筆', 'accessibility_observations', '{:.0f} 筆'),
    (LIMITS, '13 筆', 'accessibility_matched_catalog_records', '{:.0f} 筆'),
    (LIMITS, '54.1%', 'access_refuge_statarea_walking_share_within_15', '{:.1%}'),
    (
        LIMITS,
        '97.3%',
        'access_refuge_with_school_grounds_statarea_walking_share_within_15',
        '{:.1%}',
    ),
    (REVIEW, '採用 21 筆', 'reviewed_adopted', '採用 {:.0f} 筆'),
    (REVIEW, '不採用 2 筆', 'reviewed_not_adopted', '不採用 {:.0f} 筆'),
)

ACCESS_ROWS = (
    ('refuge_statarea_walking', '6.0% 29.5% 54.1% 17.2 14.0 40.7'),
    ('refuge_statarea_slow', '1.4% 9.2% 22.7% 29.5 24.1 69.8'),
    ('refuge_all_nodes_walking', '6.6% 27.7% 51.9% 18.4 14.6 43.7'),
    ('refuge_with_school_grounds_statarea_walking', '39.5% 90.0% 97.3% 6.3 5.7 12.4'),
    ('refuge_with_school_grounds_statarea_slow', '11.2% 52.6% 84.2% 10.8 9.7 21.3'),
    ('refuge_with_osm_parks_statarea_walking', '65.2% 96.5% 98.9% 4.6 4.1 9.0'),
    ('refuge_with_osm_parks_all_statarea_walking', '70.2% 97.1% 98.9% 4.4 3.9 8.6'),
    ('refuge_with_osm_parks_statarea_slow', '27.2% 76.7% 94.5% 8.0 7.0 15.3'),
    ('refuge_with_osm_parks_all_nodes_walking', '60.5% 90.1% 94.9% 5.8 4.3 15.3'),
)
SUPPLY_ROWS = (
    ('shelter_10', '78.8% 74.9% 85.2% 89.1%'),
    ('shelter_30', '91.8% 91.6% 94.5% 96.0%'),
    ('shelter_50', '95.0% 95.0% 96.6% 97.5%'),
    ('refuge_10', '72.7% 46.6% 85.0%'),
    ('refuge_30', '83.2% 78.8% 91.5%'),
    ('refuge_50', '87.6% 87.3% 93.5%'),
)
DAAN_ROWS = (
    ('10_10_A', '0.0% 3,974 3,952 4,003 21,163 54.8% 7.1 13.3 0.00'),
    ('10_10_B', '7.9% 4,390 4,342 4,416 18,760 54.8% 7.2 13.3 0.04'),
    ('10_10_C', '8.2% 4,315 4,161 4,419 18,760 53.9% 7.2 13.3 0.05'),
    ('10_30_B', '24.5% 4,890 4,798 4,963 14,078 55.1% 7.3 13.4 0.12'),
    ('10_30_C', '25.2% 4,726 4,374 4,941 14,078 52.3% 7.3 13.4 0.16'),
    ('10_60_B', '49.7% 5,575 5,489 5,618 7,070 55.6% 7.7 13.8 0.35'),
    ('10_60_C', '51.0% 5,260 4,580 5,568 7,070 48.0% 7.7 13.9 0.47'),
    ('30_60_A', '0.0% 5,182 5,072 5,287 70,354 54.4% 7.1 13.3 0.00'),
    ('30_60_B', '52.9% 9,521 9,351 9,640 26,022 55.7% 7.5 13.8 0.22'),
    ('30_60_C', '54.1% 8,679 6,336 9,509 26,022 50.0% 7.5 13.9 0.32'),
    ('50_60_A', '0.0% 6,125 6,062 6,215 119,665 54.5% 7.1 13.3 0.00'),
    ('50_60_B', '54.1% 12,067 12,006 12,112 45,733 55.6% 7.5 13.7 0.18'),
    ('50_60_C', '54.8% 11,089 8,137 12,076 45,733 50.6% 7.5 13.8 0.27'),
)


def table_references():
    access_columns = (
        ('share_within_5', '{:.1%}'),
        ('share_within_10', '{:.1%}'),
        ('share_within_15', '{:.1%}'),
        ('mean_minutes', '{:.1f}'),
        ('median_minutes', '{:.1f}'),
        ('p95_minutes', '{:.1f}'),
    )
    daan_columns = (
        ('general_unassigned_rate', '{:.1%}'),
        ('within_capacity_people', '{:,.0f}'),
        ('within_capacity_people_min', '{:,.0f}'),
        ('within_capacity_people_max', '{:,.0f}'),
        ('over_capacity_people', '{:,.0f}'),
        ('danger_exposure_share', '{:.1%}'),
        ('mean_minutes', '{:.1f}'),
        ('p95_minutes', '{:.1f}'),
        ('paired_extra_minutes', '{:.2f}'),
    )
    for doc, family, rows, columns in (
        (W3, 'access', ACCESS_ROWS, access_columns),
        (W4, 'daan', DAAN_ROWS, daan_columns),
    ):
        for case, row in rows:
            for literal, (metric, fmt) in zip(row.split(), columns, strict=True):
                yield doc, literal, f'{family}_{case}_{metric}', fmt
    for case, row in SUPPLY_ROWS:
        configs = ('100_walking_15', '100_walking_30')
        configs += (
            ('70_walking_15', '50_walking_15') if case.startswith('shelter') else ('100_slow_15',)
        )
        for literal, config in zip(row.split(), configs, strict=True):
            yield W3, literal, f'supply_{case}_{config}_unplaced_share', '{:.1%}'


def test_key_numbers_match_committed_analysis():
    entries = json.loads((ROOT / 'docs/key-numbers.json').read_text(encoding='utf-8'))
    assert len(entries) == len({entry['key'] for entry in entries})
    assert entries == extract(ROOT)


def test_key_numbers_match_documented_literals():
    entries = json.loads((ROOT / 'docs/key-numbers.json').read_text(encoding='utf-8'))
    values = {entry['key']: entry['value'] for entry in entries}
    references = (*REFERENCES, *table_references())
    documents = {p: (ROOT / p).read_text(encoding='utf-8') for p in {ref[0] for ref in references}}
    for path, literal, key, fmt in references:
        value = values[key]
        formatted = fmt(value) if callable(fmt) else fmt.format(value)
        assert literal in documents[path], (path, literal, key)
        assert literal == formatted, (path, literal, key, formatted)
