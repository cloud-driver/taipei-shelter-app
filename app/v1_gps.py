"""驗證 v1 的選用 GPS 樣本。"""

from pydantic import Field

from .api_v1 import ApiError, parse_utc
from .models import Model
from .osm_graph import haversine
from .v1_navigation import POLICY, Coordinates


class GpsFix(Model):
    location: Coordinates
    accuracy_m: float = Field(gt=0, strict=True)
    observed_at: str


def validate_gps_fix(fix, now, in_taipei):
    invalid = ApiError(422, '定位樣本的時間或精確度不符。', code='GPS_FIX_INVALID')
    try:
        age = now - parse_utc(fix.observed_at).timestamp()
    except ApiError:
        raise invalid from None
    if not -60 <= age <= POLICY['gps_max_age_seconds']:
        raise invalid
    if fix.accuracy_m > POLICY['gps_max_accuracy_m']:
        raise invalid
    if not in_taipei(fix.location.lat, fix.location.lon):
        raise ApiError(422, '定位不在臺北市內。', code='OUTSIDE_TAIPEI')
    return fix.location


def validate_presence_fixes(fixes, site, now, in_taipei, *, departing):
    invalid = ApiError(422, '需要兩筆有效且依時間排列的定位樣本。', code='GPS_FIX_INVALID')
    if fixes is None or len(fixes) != 2:
        raise invalid
    try:
        times = [parse_utc(fix.observed_at).timestamp() for fix in fixes]
    except ApiError:
        raise invalid from None
    if times[1] - times[0] < POLICY['gps_min_sample_gap_seconds']:
        raise invalid
    for fix, observed_at in zip(fixes, times, strict=True):
        point = fix.location
        if (
            not -10 <= now - observed_at <= POLICY['gps_max_age_seconds']
            or fix.accuracy_m > POLICY['gps_max_accuracy_m']
            or not in_taipei(point.lat, point.lon)
        ):
            raise invalid
    for fix in fixes:
        distance = haversine(site['lat'], site['lon'], fix.location.lat, fix.location.lon)
        if departing and distance - fix.accuracy_m < POLICY['departure_radius_m']:
            raise ApiError(422, '定位仍在名冊座標的離場範圍內。', code='GPS_INSIDE_DEPARTURE_ZONE')
        if not departing and distance + fix.accuracy_m > POLICY['arrival_radius_m']:
            raise ApiError(422, '定位超出名冊座標的報到範圍。', code='GPS_OUTSIDE_ARRIVAL_ZONE')
