"""將既有 W2 Overpass 快照縮成避難卡可查詢的捷運及輕軌站點。"""

import argparse
import json
from pathlib import Path


def build_snapshot(raw: Path, query: Path):
    data = json.loads(raw.read_text(encoding='utf-8'))
    elements = data['elements']
    stations = []
    for element in sorted(elements, key=lambda item: (item['type'], item['id'])):
        tags = element.get('tags', {})
        mode = tags.get('station')
        if mode is None and tags.get('subway') == 'yes':
            mode = 'subway'
        name = tags.get('name', '').strip()
        if tags.get('railway') != 'station' or mode not in ('subway', 'light_rail') or not name:
            continue
        point = element.get('center', element)
        stations.append(
            {
                'osm_type': element['type'],
                'osm_id': element['id'],
                'name': name,
                'station': mode,
                'lat': point['lat'],
                'lon': point['lon'],
            }
        )
    return {
        'meta': {
            'title': '© OpenStreetMap contributors',
            'license': 'ODbL 1.0',
            'page': 'https://www.openstreetmap.org/copyright',
            'source_file': raw.name,
            'source_query': query.name,
            'osm_timestamp': data['osm3s']['timestamp_osm_base'],
            'element_count': len(elements),
        },
        'stations': stations,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--raw', type=Path, required=True)
    parser.add_argument('--query', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if not args.query.is_file():
        parser.error(f'找不到來源查詢檔：{args.query}')
    snapshot = build_snapshot(args.raw, args.query)
    args.output.write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=2) + '\n', encoding='utf-8'
    )


if __name__ == '__main__':
    main()
