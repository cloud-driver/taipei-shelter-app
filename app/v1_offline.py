"""離線資料包。資料來自避難卡使用的公開名冊，與登入帳號無關。"""

import hashlib
import json
from datetime import datetime
from threading import Lock

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from fastapi.responses import JSONResponse

from .api_v1 import PREFIX, ApiError, utc_iso
from .card import ATTRIBUTION, CONTACTS, GUIDANCE, NOTICES, build_card
from .models import Model
from .scenarios import destinations
from .v1_navigation import VERSION_PATTERN, Coordinates, snapshot_versions


class EvacuationCardInput(Model):
    location: Coordinates


def _site_fields(site):
    return {
        'shelter_id': site['id'],
        'name': site['name'],
        'district': site['district'],
        'location': {'lat': site['lat'], 'lon': site['lon']},
        'address': site.get('address') or None,
        'capacity': site.get('capacity'),
    }


def build_bundle(repository):
    catalog, meta = repository.load()
    try:
        snapshot = datetime.fromisoformat(meta['snapshot_at'])
        version = meta['version']
        if snapshot.tzinfo is None or not VERSION_PATTERN.fullmatch(version):
            raise ValueError('名冊快照時間或版本無效')
    except (KeyError, TypeError, ValueError) as error:
        raise ApiError(503, '無法讀取名冊快照的時間或版本。') from error

    roster = []
    unlocated = set()
    for kind in ('refuge', 'shelter'):
        selected = destinations(catalog, kind)
        unlocated.update(
            site['id'] for site in selected['excluded'] if site['reason'] == 'unlocated'
        )
        for site in sorted(selected['usable'], key=lambda site: site['id']):
            if site['lon'] is None:
                unlocated.add(site['id'])
                continue
            roster.append({**_site_fields(site), 'kind': kind, 'entrance': None})

    notices = list(NOTICES.values())
    if unlocated:
        notices.append(f'{len(unlocated)} 處名冊場所沒有座標未列入。')
    content = {
        'catalog_version': version,
        'destinations': roster,
        'guidance': GUIDANCE,
        'contacts': [{key: contact[key] for key in ('label', 'number')} for contact in CONTACTS],
        'notices': notices,
        'attribution': ATTRIBUTION,
    }
    canonical = json.dumps(content, sort_keys=True, ensure_ascii=False, separators=(',', ':'))
    digest = hashlib.sha256(canonical.encode('utf-8')).hexdigest()
    return {
        'bundle_version': 'bundle-' + digest[:12],
        'generated_at': utc_iso(snapshot),
        **content,
    }


def _card_destination(site):
    return {
        **_site_fields(site),
        **{
            key: site[key] for key in ('distance_m', 'minutes', 'minutes_slow', 'entrance_verified')
        },
    }


def make_router(repository, current, in_taipei, rate_attempt):
    router = APIRouter(prefix=PREFIX, tags=['離線'])
    bundle_lock = Lock()

    @router.get('/offline-bundle')
    def offline_bundle(
        request: Request,
        if_none_match: str | None = Header(None, max_length=200),
        _session=Depends(current),
    ):
        with bundle_lock:
            state = request.app.state
            if not hasattr(state, 'offline_bundle'):
                state.offline_bundle = build_bundle(repository)
            bundle = state.offline_bundle
        etag = '"' + bundle['bundle_version'] + '"'
        headers = {'ETag': etag, 'Cache-Control': 'private, no-cache'}
        if if_none_match in (etag, 'W/' + etag):
            return Response(status_code=304, headers=headers)
        return JSONResponse(bundle, headers=headers)

    @router.post('/evacuation-cards', tags=['避難卡'])
    def evacuation_card(body: EvacuationCardInput, session=Depends(current)):
        try:
            rate_attempt('v1-card:' + session['user_id'], 20)
        except HTTPException as error:
            raise ApiError(error.status_code) from error
        lat, lon = body.location.lat, body.location.lon
        if not in_taipei(lat, lon):
            raise ApiError(422, '服務範圍限臺北市，這個位置不在臺北市內', code='OUTSIDE_TAIPEI')
        versions = snapshot_versions(repository)
        try:
            card = build_card(repository, lat, lon)
        except LookupError:
            raise ApiError(409, '附近找不到步行路網。', code='NO_ROUTE') from None
        if not card['refuge'] and not card['shelter']:
            raise ApiError(409, '沒有可步行抵達的名冊場所。', code='NO_ROUTE')
        return {
            'generated_at': utc_iso(datetime.fromisoformat(card['generated_at'])),
            **versions,
            **{key: card[key] for key in ('origin_snap_m', 'speed_mps', 'slow_speed_mps')},
            **{
                group: [_card_destination(site) for site in card[group]]
                for group in ('refuge', 'shelter')
            },
        }

    return router
