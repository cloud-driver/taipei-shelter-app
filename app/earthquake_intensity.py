"""Official intensity ordering shared by CWA reports and notifications."""

INTENSITY_RANK = {
    intensity: rank
    for rank, intensity in enumerate(('0', '1', '2', '3', '4', '5弱', '5強', '6弱', '6強', '7'))
}


def taipei_intensity(areas):
    return max(
        (
            area['intensity']
            for area in areas
            if area['county'] == '臺北市' and area['intensity'] in INTENSITY_RANK
        ),
        key=INTENSITY_RANK.__getitem__,
        default=None,
    )
