"""Village start points weighted by 一級發布區 (first-level statistical area) population.

W2 put each village's population on OSM ``landuse=residential`` nodes, but OSM maps residential
land use patchily: in 107 villages fewer than 5% of the walking-graph nodes are residential, so a
whole village could sit on one node. 內政部統計處 publishes population for 7,672 一級發布區 in
Taipei, much finer than 456 villages. This module uses them to place people:

1. Each 一級發布區 with people gets one start point: the walking-graph node (largest connected
   component) inside the area nearest its representative point; if no node is inside, the
   nearest component node within ``SNAP_LIMIT_M`` of that point.
2. The area belongs to the village (里) that contains its representative point.
3. A village's **2026-10** registered population is split over its areas in proportion to the
   areas' population (largest remainder, so totals stay exact). The 一級發布區 figures (2024-12)
   only shape the split inside a village; they never change a village total.
4. A village with no populated area falls back to the W2 rule (all village nodes, farthest-point
   sampling, equal shares) and is reported.

Readers for the ESRI shapefile (polygon), dBASE and SEGIS XML formats use only the standard
library, so the build runs the same on macOS and Linux.
"""

import math
import struct
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

from .origins import (
    MAX_ORIGINS,
    METHOD_ALL_NODES,
    METHOD_NEAREST,
    PolygonGrid,
    farthest_point_sample,
    largest_component,
    representative_point,
    split_whole,
)
from .osm_areas import representative_point as polygon_point
from .osm_graph import haversine
from .population import twd97_tm2_inverse

METHOD_STATAREA = 'statistical_area'
SNAP_LIMIT_M = 300
AGE_FIELDS = tuple(
    [f'A{a}A{a + 4}_CNT' for a in range(0, 100, 5)] + ['A100UP_5_CNT']
)  # 0-4 … 95-99, 100+
AGE_65_PLUS = tuple(f for f in AGE_FIELDS if f.startswith('A100') or int(f[1:].split('A')[0]) >= 65)


# ---------------------------------------------------------------- file readers


def read_dbf(path: Path, encoding: str) -> list[dict]:
    with open(path, 'rb') as f:
        header = f.read(32)
        count = struct.unpack('<I', header[4:8])[0]
        header_len, record_len = struct.unpack('<HH', header[8:12])
        fields = []
        while True:
            descriptor = f.read(32)
            if descriptor[0] == 0x0D:
                break
            name = descriptor[:11].split(b'\0')[0].decode('ascii')
            fields.append((name, descriptor[16]))
        f.seek(header_len)
        records = []
        for _ in range(count):
            raw = f.read(record_len)
            pos, record = 1, {}
            for name, length in fields:
                record[name] = raw[pos : pos + length].decode(encoding, 'replace').strip()
                pos += length
            records.append(record)
    return records


def read_shp_polygons(path: Path) -> list[list[list[list[float]]]]:
    """Polygon records as lists of rings; each ring is ``[[x, y], ...]`` in file units."""
    data = Path(path).read_bytes()
    if struct.unpack('>i', data[:4])[0] != 9994:
        raise ValueError('not an ESRI shapefile')
    pos, out = 100, []
    while pos < len(data):
        _, length_words = struct.unpack('>ii', data[pos : pos + 8])
        body = data[pos + 8 : pos + 8 + length_words * 2]
        pos += 8 + length_words * 2
        shape_type = struct.unpack('<i', body[:4])[0]
        if shape_type == 0:
            out.append([])
            continue
        if shape_type not in (5, 15, 25):
            raise ValueError(f'unsupported shape type {shape_type}')
        num_parts, num_points = struct.unpack('<ii', body[36:44])
        parts = list(struct.unpack(f'<{num_parts}i', body[44 : 44 + 4 * num_parts]))
        start = 44 + 4 * num_parts
        points = [
            list(struct.unpack('<2d', body[start + 16 * i : start + 16 * i + 16]))
            for i in range(num_points)
        ]
        bounds = parts + [num_points]
        out.append([points[bounds[i] : bounds[i + 1]] for i in range(num_parts)])
    return out


def read_population_xml(path: Path) -> tuple[str, dict[str, dict]]:
    """SEGIS 五歲年齡組人口 XML → ``(INFO_TIME, {CODE1: {'population', 'age_65_plus'}})``."""
    root = ET.parse(path).getroot()
    times, out = set(), {}
    for row in root.iter('RowData'):
        record = {child.tag: child.text for child in row}
        if not record.get('CODE1'):
            continue
        times.add(record['INFO_TIME'])
        counts = {f: int(record.get(f) or 0) for f in AGE_FIELDS}
        out[record['CODE1']] = {
            'population': sum(counts.values()),
            'age_65_plus': sum(counts[f] for f in AGE_65_PLUS),
        }
    if len(times) != 1:
        raise ValueError(f'expected one data period, found {sorted(times)}')
    return times.pop(), out


def roc_period(info_time: str) -> str:
    """'113Y12M' → '2024-12'."""
    year, month = info_time.rstrip('M').split('Y')
    return f'{int(year) + 1911}-{int(month):02d}'


def is_clockwise(ring) -> bool:
    return (
        sum((x2 - x1) * (y2 + y1) for (x1, y1), (x2, y2) in zip(ring, ring[1:], strict=False)) > 0
    )


def read_areas(shp: Path, population: dict[str, dict]) -> list[dict]:
    """Join boundaries and population by CODE1; outer rings converted to lon/lat."""
    records = read_dbf(shp.with_suffix('.dbf'), _encoding(shp))
    shapes = read_shp_polygons(shp)
    if len(records) != len(shapes):
        raise ValueError('dbf and shp record counts differ')
    areas = []
    for record, rings in zip(records, shapes, strict=True):
        code = record['CODE1']
        if code not in population:
            raise ValueError(f'no population for {code}')
        # Shapefile outer rings are clockwise; holes (counter-clockwise) are dropped.
        outer = [[list(twd97_tm2_inverse(x, y)) for x, y in r] for r in rings if is_clockwise(r)]
        areas.append({'code': code, **population[code], 'rings': outer})
    missing = set(population) - {a['code'] for a in areas}
    if missing:
        raise ValueError(f'{len(missing)} population codes have no boundary')
    return areas


def _encoding(shp: Path) -> str:
    cpg = shp.with_suffix('.cpg')
    name = cpg.read_text().strip().lower() if cpg.exists() else 'utf-8'
    return 'cp950' if name in ('big5', 'cp950') else name


# ---------------------------------------------------------------- start points


class NodeGrid:
    def __init__(self, nodes, cell=0.002):
        self.cell = cell
        self.cells = defaultdict(list)
        for n in nodes:
            self.cells[self._key(n['lon'], n['lat'])].append(n)

    def _key(self, lon, lat):
        return math.floor(lon / self.cell), math.floor(lat / self.cell)

    def nearest(self, lon, lat, limit_m):
        cx, cy = self._key(lon, lat)
        reach = math.ceil(limit_m / 200) + 1
        best = None
        for i in range(cx - reach, cx + reach + 1):
            for j in range(cy - reach, cy + reach + 1):
                for n in self.cells.get((i, j), ()):
                    d = haversine(lat, lon, n['lat'], n['lon'])
                    if d <= limit_m and (best is None or d < best[0]):
                        best = (d, n)
        return best


def build_statarea_origins(villages, features, nodes, edges, areas):
    """One entry per village, like ``origins.build_origins``, plus a report of the join."""
    component = largest_component(nodes, edges)
    graph_nodes = [n for n in nodes if n['id'] in component]
    by_code = {f['properties']['boundary_code']: f for f in features}
    village_grid = PolygonGrid([(code, f['geometry']) for code, f in by_code.items()])
    area_grid = PolygonGrid(
        [
            (i, {'type': 'MultiPolygon', 'coordinates': [[r] for r in a['rings']]})
            for i, a in enumerate(areas)
            if a['rings']
        ]
    )
    node_grid = NodeGrid(graph_nodes)
    inside_area = defaultdict(list)
    inside_village = defaultdict(list)
    for n in graph_nodes:
        i = area_grid.find(n['lon'], n['lat'])
        if i is not None:
            inside_area[i].append(n)
        code = village_grid.find(n['lon'], n['lat'])
        if code is not None:
            inside_village[code].append(n)

    report = {
        'areas': len(areas),
        'areas_without_people': 0,
        'areas_outside_villages': [],
        'node_inside_area': 0,
        'node_nearby': 0,
        'areas_without_node': [],
        'population_in_used_areas': 0,
    }
    parts = defaultdict(dict)  # village code -> node id -> [node, weight, codes]
    for i, area in enumerate(areas):
        if area['population'] == 0:
            report['areas_without_people'] += 1
            continue
        if not area['rings']:
            report['areas_without_node'].append(area['code'])
            continue
        _, point, _ = polygon_point(area['rings'])
        code = village_grid.find(*point) if point else None
        if code is None:
            report['areas_outside_villages'].append(area['code'])
            continue
        candidates = inside_area.get(i)
        if candidates:
            node = min(candidates, key=lambda n: haversine(point[1], point[0], n['lat'], n['lon']))
            report['node_inside_area'] += 1
        else:
            found = node_grid.nearest(point[0], point[1], SNAP_LIMIT_M)
            if found is None:
                report['areas_without_node'].append(area['code'])
                continue
            node = found[1]
            report['node_nearby'] += 1
        report['population_in_used_areas'] += area['population']
        slot = parts[code].setdefault(node['id'], [node, 0, []])
        slot[1] += area['population']
        slot[2].append(area['code'])

    entries, fallback = [], []
    for row in villages:
        code = row['boundary_code']
        total = row['registered_population']
        if parts.get(code):
            slots = sorted(parts[code].values(), key=lambda s: s[0]['id'])
            shares = split_by_weight(total, [s[1] for s in slots])
            origins = [
                {
                    'node': node['id'],
                    'lat': node['lat'],
                    'lon': node['lon'],
                    'population': share,
                    'areas': sorted(codes),
                }
                for (node, _, codes), share in zip(slots, shares, strict=True)
            ]
            method, candidates = METHOD_STATAREA, len(slots)
        else:
            fallback.append(code)
            pool = inside_village.get(code)
            if pool:
                method = METHOD_ALL_NODES
            else:
                lon, lat = representative_point(by_code[code]['geometry'])
                pool = [node_grid.nearest(lon, lat, 5000)[1]]
                method = METHOD_NEAREST
            picked = farthest_point_sample(pool, MAX_ORIGINS)
            origins = [
                {'node': n['id'], 'lat': n['lat'], 'lon': n['lon'], 'population': s}
                for n, s in zip(picked, split_whole(total, len(picked)), strict=True)
            ]
            candidates = len(pool)
        entries.append(
            {
                'boundary_code': code,
                'district': row['district'],
                'village': row['village'],
                'registered_population': total,
                'method': method,
                'candidate_nodes': candidates,
                'origins': origins,
            }
        )
    report['fallback_villages'] = fallback
    return entries, report


def split_by_weight(total: int, weights: list[int]) -> list[int]:
    """Split ``total`` in proportion to ``weights`` as whole numbers (largest remainder)."""
    weight_sum = sum(weights)
    if weight_sum <= 0:
        return split_whole(total, len(weights))
    exact = [total * w / weight_sum for w in weights]
    floors = [math.floor(e) for e in exact]
    leftover = total - sum(floors)
    order = sorted(range(len(weights)), key=lambda i: (-(exact[i] - floors[i]), i))
    for i in order[:leftover]:
        floors[i] += 1
    return floors
