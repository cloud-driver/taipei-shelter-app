import pytest


@pytest.mark.parametrize(
    'path', ['/', '/card', '/admin', '/test', '/docs', '/sw.js', '/static/card.js']
)
def test_web_assets_require_revalidation(client, path):
    response = client.get(path)
    assert response.status_code == 200
    assert response.headers['cache-control'] == 'no-cache'
    assert response.headers['etag']
    assert response.headers['last-modified']


def test_static_etag_revalidation_keeps_cache_policy(client):
    initial = client.get('/static/card.js')
    response = client.get('/static/card.js', headers={'If-None-Match': initial.headers['etag']})
    assert response.status_code == 304
    assert response.headers['cache-control'] == 'no-cache'


def test_service_worker_scope_and_api_cache_policy(client):
    assert client.get('/sw.js').headers['service-worker-allowed'] == '/'
    assert client.get('/api/health').headers['cache-control'] == 'no-store'
