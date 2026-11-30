"""Polygons from raw Overpass ``out geom`` elements (parks, residential land use).

Multipolygon relations often split an outer ring over several ways, so ``stitch`` joins the
segments end to end. Inner rings (holes) are ignored: they are rare in these layers and only
matter for point tests near a courtyard, which the analysis does not depend on.
"""

from .osm_graph import haversine
from .population import contains, twd97_tm2


def _closed(ring) -> bool:
    return len(ring) >= 4 and ring[0] == ring[-1]


def stitch(segments: list[list[list[float]]]) -> list[list[list[float]]]:
    """Join open segments that share end points into closed rings; drop any that never close."""
    rings, pending = [], [s[:] for s in segments if len(s) >= 2]
    while pending:
        ring = pending.pop()
        changed = True
        while not _closed(ring) and changed:
            changed = False
            for i, seg in enumerate(pending):
                if seg[0] == ring[-1]:
                    ring += seg[1:]
                elif seg[-1] == ring[-1]:
                    ring += seg[-2::-1]
                elif seg[-1] == ring[0]:
                    ring = seg[:-1] + ring
                elif seg[0] == ring[0]:
                    ring = seg[:0:-1] + ring
                else:
                    continue
                pending.pop(i)
                changed = True
                break
        if _closed(ring):
            rings.append(ring)
    return rings


def outer_rings(element: dict) -> list[list[list[float]]]:
    """Closed outer rings as [lon, lat] lists, from a way or a multipolygon relation."""
    if element['type'] == 'way':
        ring = [[p['lon'], p['lat']] for p in element.get('geometry', [])]
        return [ring] if _closed(ring) else []
    if element['type'] == 'relation':
        segments = [
            [[p['lon'], p['lat']] for p in member['geometry']]
            for member in element.get('members', [])
            if member.get('role') in ('outer', '') and member.get('geometry')
        ]
        return stitch(segments)
    return []


def ring_area_and_centroid(ring):
    """Area in m² (EPSG:3826) and the planar centroid in lon/lat; parks are small enough that
    the lon/lat centroid is indistinguishable from the projected one."""
    points = [twd97_tm2(lon, lat) for lon, lat in ring]
    area_m2 = sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(points, points[1:], strict=False))
    area = cx = cy = 0.0
    for (x1, y1), (x2, y2) in zip(ring, ring[1:], strict=False):
        cross = x1 * y2 - x2 * y1
        area += cross
        cx += (x1 + x2) * cross
        cy += (y1 + y2) * cross
    if area == 0:
        return 0.0, None
    return abs(area_m2) / 2, (cx / (3 * area), cy / (3 * area))


def representative_point(rings):
    """Area (m²) and a point inside the largest ring: its centroid, else the nearest inside grid
    point to the centroid."""
    best = max(rings, key=lambda r: ring_area_and_centroid(r)[0])
    area = sum(ring_area_and_centroid(r)[0] for r in rings)
    _, centroid = ring_area_and_centroid(best)
    geometry = {'type': 'Polygon', 'coordinates': [best]}
    if centroid and contains(geometry, *centroid):
        return area, centroid, 'polygon_centroid'
    lons = [p[0] for p in best]
    lats = [p[1] for p in best]
    steps = 24
    inside = [
        (
            min(lons) + (max(lons) - min(lons)) * i / steps,
            min(lats) + (max(lats) - min(lats)) * j / steps,
        )
        for i in range(1, steps)
        for j in range(1, steps)
    ]
    inside = [p for p in inside if contains(geometry, *p)]
    if not inside:
        return area, None, 'none'
    target = centroid or (sum(lons) / len(lons), sum(lats) / len(lats))
    point = min(inside, key=lambda p: haversine(p[1], p[0], target[1], target[0]))
    return area, point, 'inside_grid_point'
