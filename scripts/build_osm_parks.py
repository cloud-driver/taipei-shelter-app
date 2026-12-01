"""Build the OSM-park destinations for the W3 refuge sensitivity case.

Reads two raw Overpass downloads kept in ``.local/`` (named parks from W2, unnamed parks from
W3), applies the rules in ``app/osm_parks.py`` and writes the selected parks with the rules,
counts, exclusions and input hashes. The output is the only file the access analysis reads, so
the analysis reruns without the downloads.

Usage::

    python scripts/build_osm_parks.py --named .local/w2/osm-parks.json \\
        --unnamed .local/w3/osm-unnamed-parks.json \\
        --output data/public/osm-park-destinations.json
"""

import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.osm_parks import EXCLUDED_ACCESS, EXCLUDED_NAME_WORDS, MIN_AREA_M2, select
from app.population import STAT_MONTH, VillageIndex, read_boundaries
from app.scenarios import DUPLICATE_RADIUS_M, destinations


def _load(path: Path) -> tuple[dict, str]:
    raw = path.read_bytes()
    return json.loads(raw), hashlib.sha256(raw).hexdigest()


def main():
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--named', type=Path, required=True)
    parser.add_argument('--unnamed', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--input-root', type=Path, default=root)
    args = parser.parse_args()

    named, named_sha = _load(args.named)
    unnamed, unnamed_sha = _load(args.unnamed)
    catalog = json.loads((args.input_root / 'data/public/catalog.json').read_text(encoding='utf-8'))
    registry = destinations(catalog, 'refuge')['usable']
    reviewed = json.loads(
        (args.input_root / 'data/public/reviewed-coordinates.json').read_text(encoding='utf-8')
    )
    reviewed_osm = {s['osm']: s['id'] for s in reviewed['sites'] if s['decision'] == 'adopted'}

    result = select(
        named['elements'],
        unnamed['elements'],
        registry,
        reviewed_osm,
        VillageIndex(
            read_boundaries(
                args.input_root / f'data/public/population/villages-{STAT_MONTH}.geojson'
            )
        ),
    )
    report = {
        'description': (
            'W3「OSM 公園」敏感度的目的地：名冊外的 OSM 公園，只算步行時間、不加容量。'
            '代表點在公園面內（面積重心，或面內最接近重心的格點），不是入口。'
        ),
        'license': 'OpenStreetMap，ODbL 1.0，© OpenStreetMap contributors',
        'rules': {
            'osm_tag': 'leisure=park（封閉 way 或 multipolygon relation）',
            'min_area_m2': MIN_AREA_M2,
            'excluded_name_words': list(EXCLUDED_NAME_WORDS),
            'excluded_access': list(EXCLUDED_ACCESS),
            'within': '代表點落在臺北市里界內',
            'registry_duplicate': (
                'OSM 編號已用於 reviewed-coordinates.json；或名冊點落在公園面內；'
                f'或同區、{DUPLICATE_RADIUS_M} m 內、名稱去掉結尾字母數字後相同'
            ),
            'parts_dropped': '代表點落在名冊重複公園面內的公園；未命名且落在有名稱公園面內的公園',
            'decided': '2026-11-30',
        },
        'inputs': {
            'named': {
                'file': args.named.as_posix(),
                'sha256': named_sha,
                'osm_timestamp': named['osm3s']['timestamp_osm_base'],
            },
            'unnamed': {
                'file': args.unnamed.as_posix(),
                'sha256': unnamed_sha,
                'osm_timestamp': unnamed['osm3s']['timestamp_osm_base'],
            },
        },
        'counts': {
            'named': len(result['named']),
            'unnamed': len(result['unnamed']),
            'named_area_m2': sum(p['area_m2'] for p in result['named']),
            'unnamed_area_m2': sum(p['area_m2'] for p in result['unnamed']),
        },
        'excluded': result['excluded'],
        'registry_duplicates': result['registry_duplicates'],
        'named': result['named'],
        'unnamed': result['unnamed'],
    }
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=1) + '\n', 'utf-8')
    print(json.dumps(report['counts'], ensure_ascii=False))
    print(json.dumps(report['excluded'], ensure_ascii=False))
    print(len(report['registry_duplicates']), 'registry duplicates')


if __name__ == '__main__':
    main()
