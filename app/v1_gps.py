"""驗證 v1 的選用 GPS 樣本。"""

from pydantic import Field

from .api_v1 import ApiError, parse_utc
from .models import Model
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
