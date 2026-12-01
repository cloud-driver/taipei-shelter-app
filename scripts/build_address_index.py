"""用既有臺北市門牌 CSV 建立避難卡的壓縮門牌索引。"""

import argparse
import csv
import gzip
import hashlib
import json
import math
import re
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.address_index import ADDRESS_SOURCE, BASE_NUMBER, normalize_place_text, normalize_street
from app.population import ROOT, STAT_MONTH, VillageIndex, read_boundaries, twd97_tm2_inverse

# 只供比對驗證。實際對照由名冊里的行政區集合交集得出。
EXPECTED_DISTRICTS = {
    '63000010': '松山區',
    '63000020': '信義區',
    '63000030': '大安區',
    '63000040': '中山區',
    '63000050': '中正區',
    '63000060': '大同區',
    '63000070': '萬華區',
    '63000080': '文山區',
    '63000090': '南港區',
    '63000100': '內湖區',
    '63000110': '士林區',
    '63000120': '北投區',
}
SAMPLE_EVERY = 97
MAX_BYTES = 8_000_000
DOORPLATE = re.compile(rf'({BASE_NUMBER})號')


def derive_districts(catalog, villages_by_code):
    districts_by_village = defaultdict(set)
    for site in catalog:
        if site.get('village') and site.get('district'):
            districts_by_village[site['village']].add(site['district'])

    mapping = {}
    for code, villages in sorted(villages_by_code.items()):
        matches = [districts_by_village[v] for v in villages if v in districts_by_village]
        districts = set.intersection(*matches) if matches else set()
        if len(districts) != 1:
            raise ValueError(f'行政區代碼 {code} 無法由名冊唯一判定：{sorted(districts)}')
        mapping[code] = districts.pop()
    return mapping


def check_geometry(mapping, sampled_districts):
    agreement = {}
    for code, district in mapping.items():
        counts = sampled_districts[code]
        sampled = counts.total()
        matched = counts[district]
        if not sampled or 100 * matched < 99 * sampled:
            raise ValueError(f'行政區 {code} {district} 里界抽樣比對未達 99%：{matched}/{sampled}')
        agreement[code] = {
            'sampled': sampled,
            'matched': matched,
            'percent': 100 * matched / sampled,
        }
    return agreement


def build_index(
    raw, output, catalog, village_index, expected_districts, *, sample_every=SAMPLE_EVERY
):
    villages_by_code = defaultdict(set)
    sampled_districts = defaultdict(Counter)
    first = {}
    conflicts = set()
    rows = skipped = 0
    with raw.open(encoding='utf-8-sig', newline='') as csv_file:
        for rows, row in enumerate(csv.DictReader(csv_file), start=1):
            code, village = row['鄉鎮市區代碼'], row['村里']
            villages_by_code[code].add(village)
            x, y = float(row['橫座標']), float(row['縱座標'])
            if not math.isfinite(x) or not math.isfinite(y):
                raise ValueError(f'門牌第 {rows} 筆座標無效')
            if rows % sample_every == 0:
                area = village_index.locate(*twd97_tm2_inverse(x, y))
                sampled_districts[code][area['district'] if area else None] += 1

            number = DOORPLATE.match(normalize_place_text(row['號']))
            if number is None:
                skipped += 1
                continue
            street = normalize_street(normalize_place_text(row['街路段'] + row['巷'] + row['弄']))
            key = (code, street, number[1])
            point = (x, y)
            previous = first.setdefault(key, (village, point))
            if previous[1] != point:
                conflicts.add(key)

    mapping = derive_districts(catalog, villages_by_code)
    agreement = check_geometry(mapping, sampled_districts)
    if mapping != expected_districts:
        raise ValueError(f'推導的行政區代碼對照與已查核對照不符：{mapping}')

    streets = {}
    for (code, street, number), (village, (x, y)) in first.items():
        lon, lat = twd97_tm2_inverse(x, y)
        streets.setdefault(street, {}).setdefault(mapping[code], {})[number] = [
            village or None,
            round(lat, 6),
            round(lon, 6),
        ]

    with raw.open('rb') as binary:
        sha256 = hashlib.file_digest(binary, 'sha256').hexdigest()
    meta = {
        'source': ADDRESS_SOURCE,
        'raw_file': raw.name,
        'sha256': sha256,
        'raw_rows': rows,
        'base_addresses': len(first),
        'conflicts': len(conflicts),
        'skipped_number_rows': skipped,
        'district_mapping': mapping,
        'district_verification': {
            'method': '以各代碼在名冊找到的村里求行政區集合交集；由 TWD97 TM2 轉 WGS84 後依里界核對。',
            'sample_every': sample_every,
            'agreement': agreement,
        },
        'build_date': datetime.now(UTC).date().isoformat(),
    }
    content = json.dumps(
        {'meta': meta, 'streets': streets}, ensure_ascii=False, separators=(',', ':')
    )
    with TemporaryDirectory(dir=output.parent) as temporary:
        candidate = Path(temporary) / output.name
        with (
            candidate.open('wb') as target,
            gzip.GzipFile(filename='', fileobj=target, mode='wb', mtime=0) as compressed,
        ):
            compressed.write(content.encode('utf-8'))
        size = candidate.stat().st_size
        if size > MAX_BYTES:
            raise ValueError(f'門牌索引為 {size} 位元組，超過 {MAX_BYTES} 位元組上限')
        candidate.replace(output)
    return meta, size


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--raw', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--input-root', type=Path, default=ROOT)
    args = parser.parse_args()
    catalog = json.loads((args.input_root / 'data/public/catalog.json').read_text(encoding='utf-8'))
    try:
        meta, size = build_index(
            args.raw,
            args.output,
            catalog,
            VillageIndex(
                read_boundaries(
                    args.input_root / f'data/public/population/villages-{STAT_MONTH}.geojson'
                )
            ),
            EXPECTED_DISTRICTS,
        )
    except (OSError, ValueError) as error:
        parser.exit(1, f'門牌索引建置停止：{error}\n')
    print(json.dumps({**meta, 'compressed_bytes': size}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
