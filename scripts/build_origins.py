"""Build several residential start points per village from the walking graph and OSM land use.

See ``app/origins.py`` for the rules. The residential land use is a raw Overpass download
(``out geom``) kept in ``.local/``; the output keeps only graph node ids, coordinates and
population shares, so it is small and can live in the repository.

Usage::

    # Base (11/30 revision): weighted by 一級發布區 population (內政部統計處, kept in .local/)
    python scripts/build_origins.py --residential .local/w2/osm-residential.json \\
        --statarea-shp .local/statarea/boundaries/G97_63000_U0201_2015.shp \\
        --statarea-xml .local/statarea/taipei-level1-age5.xml \\
        --output data/public/population/origins-2026-10.json
    python scripts/build_origins.py --residential .local/w2/osm-residential.json \\
        --ignore-residential --output data/public/population/origins-all-nodes-2026-10.json

``--ignore-residential`` is the comparison case: OSM maps residential land use far less in the
city centre (中正、中山、大同、萬華), so W3 reports results with and without it.
"""

import argparse
import gzip
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.origins import MAX_ORIGINS, build_origins
from app.osm_areas import outer_rings
from app.population import STAT_MONTH, read_boundaries, read_villages
from app.statarea import build_statarea_origins, read_areas, read_population_xml, roc_period


def main():
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--residential', type=Path, required=True)
    parser.add_argument('--graph', type=Path, default=root / 'data/public/walking-graph.json.gz')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--ignore-residential', action='store_true')
    parser.add_argument('--statarea-shp', type=Path)
    parser.add_argument('--statarea-xml', type=Path)
    parser.add_argument('--input-root', type=Path, default=root)
    args = parser.parse_args()

    raw = args.residential.read_bytes()
    osm = json.loads(raw)
    if osm.get('remark'):
        raise SystemExit('Incomplete Overpass response: ' + osm['remark'])
    rings = [ring for element in osm['elements'] for ring in outer_rings(element)]
    with gzip.open(args.graph, 'rt', encoding='utf-8') as f:
        graph = json.load(f)
    villages = read_villages(args.input_root / f'data/public/population/villages-{STAT_MONTH}.csv')
    statarea = None
    if args.statarea_shp:
        info_time, population = read_population_xml(args.statarea_xml)
        areas = read_areas(args.statarea_shp, population)
        entries, join = build_statarea_origins(
            villages,
            read_boundaries(
                args.input_root / f'data/public/population/villages-{STAT_MONTH}.geojson'
            ),
            graph['nodes'],
            graph['edges'],
            areas,
        )
        statarea = {
            'source': '內政部統計處 一級發布區圖（data.gov.tw/dataset/20597）、統計區五歲年齡組人口統計（data.gov.tw/dataset/18255）',
            'license': '政府資料開放授權條款第 1 版',
            'population_period': roc_period(info_time),
            'boundary_file': args.statarea_shp.name,
            'boundary_sha256': hashlib.sha256(args.statarea_shp.read_bytes()).hexdigest(),
            'population_sha256': hashlib.sha256(args.statarea_xml.read_bytes()).hexdigest(),
            'population_total': sum(a['population'] for a in areas),
            'join': join,
        }
    else:
        used = [] if args.ignore_residential else rings
        entries = build_origins(
            villages,
            read_boundaries(
                args.input_root / f'data/public/population/villages-{STAT_MONTH}.geojson'
            ),
            graph['nodes'],
            graph['edges'],
            used,
        )

    total = sum(e['registered_population'] for e in entries)
    allocated = sum(o['population'] for e in entries for o in e['origins'])
    if allocated != total or total != sum(v['registered_population'] for v in villages):
        raise SystemExit(f'population not preserved: {allocated} vs {total}')
    report = {
        'stat_month': STAT_MONTH,
        'max_origins_per_village': MAX_ORIGINS,
        'walking_graph_timestamp': graph['timestamp'],
        'residential_osm_timestamp': osm['osm3s']['timestamp_osm_base'],
        'residential_source_sha256': hashlib.sha256(raw).hexdigest(),
        'residential_polygons': len(rings),
        'residential_used': not args.ignore_residential and statarea is None,
        **({'statistical_areas': statarea} if statarea is not None else {}),
        'license': (
            'ODbL 1.0, © OpenStreetMap contributors（節點座標）；人口：臺北市民政局'
            + ('；一級發布區：內政部統計處' if statarea else '')
        ),
        'assumption': (
            '各里 2026-10 戶籍人口依里內一級發布區 2024-12 人口比例分給各發布區的代表節點；'
            '沒有發布區的里平均分到里內節點。'
            if statarea
            else '每個起點平均分到該里戶籍人口；OSM 沒有每個節點的居住人數。'
        ),
        'methods': dict(Counter(e['method'] for e in entries)),
        'villages': len(entries),
        'origins': sum(len(e['origins']) for e in entries),
        'registered_population': total,
        'entries': entries,
    }
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, separators=(',', ':')) + '\n', encoding='utf-8'
    )
    summary = {k: v for k, v in report.items() if k != 'entries'}
    if statarea:
        join = statarea['join']
        summary['statistical_areas'] = {
            **{k: v for k, v in statarea.items() if k != 'join'},
            'join': {k: (len(v) if isinstance(v, list) else v) for k, v in join.items()},
        }
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == '__main__':
    main()
