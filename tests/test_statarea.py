import struct

import pytest

from app.population import twd97_tm2, twd97_tm2_inverse
from app.statarea import (
    METHOD_STATAREA,
    build_statarea_origins,
    is_clockwise,
    read_areas,
    read_dbf,
    read_population_xml,
    read_shp_polygons,
    roc_period,
    split_by_weight,
)


def test_inverse_projection_round_trips():
    for lon, lat in [(121.5, 25.03), (121.62, 25.18), (121.45, 24.97)]:
        back = twd97_tm2_inverse(*twd97_tm2(lon, lat))
        assert back == pytest.approx((lon, lat), abs=1e-8)


def test_split_by_weight_keeps_the_total_and_proportions():
    assert split_by_weight(100, [1, 3]) == [25, 75]
    parts = split_by_weight(10, [1, 1, 1])
    assert sum(parts) == 10 and sorted(parts) == [3, 3, 4]
    assert split_by_weight(7, [0, 0]) == [4, 3]  # no weights: equal split


def test_roc_period():
    assert roc_period('113Y12M') == '2024-12'
    assert roc_period('115Y6M') == '2026-06'


def write_shapefile(base, rings_by_record, records, encoding='cp950'):
    """Minimal polygon shapefile + dBASE writer, just enough for the readers."""
    bodies = []
    for rings in rings_by_record:
        points = [p for r in rings for p in r]
        parts, start = [], 0
        for r in rings:
            parts.append(start)
            start += len(r)
        body = struct.pack('<i4d', 5, 0, 0, 0, 0) + struct.pack('<ii', len(rings), len(points))
        body += struct.pack(f'<{len(parts)}i', *parts)
        body += b''.join(struct.pack('<2d', *p) for p in points)
        bodies.append(body)
    content = b''.join(struct.pack('>ii', i + 1, len(b) // 2) + b for i, b in enumerate(bodies))
    header = struct.pack('>i5ii', 9994, 0, 0, 0, 0, 0, (100 + len(content)) // 2)
    header += struct.pack('<ii4d4d', 1000, 5, 0, 0, 0, 0, 0, 0, 0, 0)
    base.with_suffix('.shp').write_bytes(header + content)
    fields = [('CODE1', 16), ('TOWN', 10)]
    record_len = 1 + sum(n for _, n in fields)
    head = struct.pack(
        '<B3BIHH20x', 3, 0, 0, 0, len(records), 32 + 32 * len(fields) + 1, record_len
    )
    desc = b''.join(
        name.encode().ljust(11, b'\0') + b'C' + b'\0' * 4 + bytes([n]) + b'\0' * 15
        for name, n in fields
    )
    rows = b''.join(
        b' ' + b''.join(r[name].encode(encoding).ljust(n, b' ') for name, n in fields)
        for r in records
    )
    base.with_suffix('.dbf').write_bytes(head + desc + b'\r' + rows + b'\x1a')
    base.with_suffix('.cpg').write_text('Big5')


def square(x, y, size):
    """Clockwise square in TM2 metres (shapefile outer ring order)."""
    return [[x, y], [x, y + size], [x + size, y + size], [x + size, y], [x, y]]


def test_shapefile_and_dbf_readers(tmp_path):
    base = tmp_path / 'areas'
    write_shapefile(
        base,
        [[square(300000, 2770000, 100)], [square(300200, 2770000, 100)]],
        [{'CODE1': 'A6301-01-001', 'TOWN': '松山區'}, {'CODE1': 'A6301-01-002', 'TOWN': '松山區'}],
    )
    shapes = read_shp_polygons(base.with_suffix('.shp'))
    assert len(shapes) == 2 and shapes[0][0][1] == [300000, 2770100]
    assert is_clockwise(shapes[0][0])
    records = read_dbf(base.with_suffix('.dbf'), 'cp950')
    assert records[1] == {'CODE1': 'A6301-01-002', 'TOWN': '松山區'}
    areas = read_areas(
        base.with_suffix('.shp'), {r['CODE1']: {'population': 5, 'age_65_plus': 1} for r in records}
    )
    lon, lat = areas[0]['rings'][0][0]
    assert (lon, lat) == pytest.approx(twd97_tm2_inverse(300000, 2770000))


def test_population_xml(tmp_path):
    def row(code, time='113Y12M', a0=10, old=3):
        return (
            f'<RowData><INFO_TIME>{time}</INFO_TIME><CODE1>{code}</CODE1>'
            f'<A0A4_CNT>{a0}</A0A4_CNT><A60A64_CNT>2</A60A64_CNT><A65A69_CNT>{old}</A65A69_CNT>'
            f'<A100UP_5_CNT>1</A100UP_5_CNT></RowData>'
        )

    path = tmp_path / 'pop.xml'
    path.write_text(f'<Result><RowDataList>{row("X-1")}{row("X-2", a0=0)}</RowDataList></Result>')
    period, data = read_population_xml(path)
    assert period == '113Y12M'
    assert data['X-1'] == {'population': 16, 'age_65_plus': 4}
    path.write_text(
        f'<Result><RowDataList>{row("X-1")}{row("X-2", "114Y6M")}</RowDataList></Result>'
    )
    with pytest.raises(ValueError):
        read_population_xml(path)


def lonlat_square(lon, lat, size):
    return [[lon, lat], [lon + size, lat], [lon + size, lat + size], [lon, lat + size], [lon, lat]]


def test_build_statarea_origins_splits_village_totals_by_area_population():
    # Two villages side by side (0.01° squares); a node every 0.002°.
    villages = [
        {'boundary_code': 'V1', 'district': 'D', 'village': '甲', 'registered_population': 1000},
        {'boundary_code': 'V2', 'district': 'D', 'village': '乙', 'registered_population': 50},
    ]
    features = [
        {'properties': {'boundary_code': 'V1'}, 'geometry': {'type': 'Polygon', 'coordinates': [lonlat_square(121.50, 25.00, 0.01)]}},
        {'properties': {'boundary_code': 'V2'}, 'geometry': {'type': 'Polygon', 'coordinates': [lonlat_square(121.51, 25.00, 0.01)]}},
    ]  # fmt: skip
    nodes = [
        {'id': f'n{i}-{j}', 'lon': 121.5005 + 0.002 * i, 'lat': 25.0005 + 0.002 * j}
        for i in range(10)
        for j in range(5)
    ]
    edges = [{'a': f'n{i}-{j}', 'b': f'n{i + 1}-{j}'} for i in range(9) for j in range(5)] + [
        {'a': f'n{i}-{j}', 'b': f'n{i}-{j + 1}'} for i in range(10) for j in range(4)
    ]
    areas = [
        {'code': 'A1', 'population': 90, 'rings': [lonlat_square(121.500, 25.000, 0.005)]},
        {'code': 'A2', 'population': 270, 'rings': [lonlat_square(121.505, 25.005, 0.005)]},
        {'code': 'A3', 'population': 0, 'rings': [lonlat_square(121.500, 25.005, 0.005)]},
        # Too small to contain a node: snaps to the nearest node within 300 m.
        {'code': 'A4', 'population': 40, 'rings': [lonlat_square(121.5150, 25.0050, 0.0003)]},
    ]
    entries, report = build_statarea_origins(villages, features, nodes, edges, areas)
    by = {e['boundary_code']: e for e in entries}
    v1 = by['V1']
    assert v1['method'] == METHOD_STATAREA
    assert sorted(o['population'] for o in v1['origins']) == [250, 750]  # 90 : 270
    assert {c for o in v1['origins'] for c in o['areas']} == {'A1', 'A2'}
    assert sum(o['population'] for o in by['V2']['origins']) == 50
    assert by['V2']['origins'][0]['areas'] == ['A4']
    assert report['areas_without_people'] == 1 and report['node_nearby'] == 1
    assert report['fallback_villages'] == []
