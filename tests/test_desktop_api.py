import httpx
from fastapi.testclient import TestClient
from app import main
from app.services import Settings


def settings(monkeypatch):
    cfg = Settings('https://archive.test','https://example.supabase.co',
                   'sb_publishable_example','owner@example.test','unused','', '',True,128)
    monkeypatch.setattr(main, 'cfg', cfg)
    return cfg


def test_desktop_bootstrap_only_returns_publishable_config(monkeypatch):
    cfg = settings(monkeypatch)
    client = TestClient(main.app)
    assert client.get('/api/desktop/bootstrap').json() == {'url': cfg.sb, 'publishable_key': cfg.anon}
    cfg.anon = 'sb_secret_misconfigured'
    assert client.get('/api/desktop/bootstrap').status_code == 503


def test_bearer_requires_valid_owner_and_preserves_origin(monkeypatch):
    cfg = settings(monkeypatch)
    client = TestClient(main.app)
    headers = {'Authorization': 'Bearer test-access'}
    assert client.get('/api/importers').status_code == 401
    monkeypatch.setattr(main.httpx, 'get', lambda *a, **kw: httpx.Response(401))
    assert client.get('/api/importers', headers=headers).status_code == 401
    def identity(url, headers, timeout):
        assert url == cfg.sb + '/auth/v1/user'
        assert headers['Authorization'] == 'Bearer test-access'
        return httpx.Response(200, json={'id': 'test-id','email':'owner@example.test'})
    monkeypatch.setattr(main.httpx, 'get', identity)
    assert client.get('/api/importers', headers=headers).json()['chatgpt']['status'] == 'reserved'
    assert client.post('/api/pcloud/start', headers=headers).status_code == 403
    cfg.owner_email = 'different@example.test'
    assert client.get('/api/importers', headers=headers).status_code == 403

