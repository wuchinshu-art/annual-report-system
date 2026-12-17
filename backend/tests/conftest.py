import os, sqlite3
from pathlib import Path
import pytest

os.environ.update(AUTH_DEV='1', ADMIN_ACCOUNTS='admin', APP_ENV='test')
SAMPLES = Path(os.environ.get('TEMPLATE_DIR', Path(__file__).resolve().parents[2] / 'templates'))
DOCX, XLSX = SAMPLES / '年報範本.docx', SAMPLES / '章節對照清單.xlsx'

from fastapi.testclient import TestClient  # noqa: E402
from app import config  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'DATA_DIR', tmp_path)
    monkeypatch.setattr(config, 'DB_PATH', tmp_path / 'app.db')
    with TestClient(app):
        yield


@pytest.fixture
def login():
    def _login(account):
        c = TestClient(app)
        assert c.post('/api/auth/login', json={'account': account}).status_code == 200
        return c
    return _login


@pytest.fixture
def raw():
    def _raw():
        cx = sqlite3.connect(config.DB_PATH)
        cx.execute('pragma foreign_keys=on')
        return cx
    return _raw


@pytest.fixture
def world(login):
    """admin 匯入範本、開 alice/bob 為 pm；回傳各角色的 client。"""
    admin = login('admin')                      # ADMIN_ACCOUNTS 的第一位 admin 首次登入時建立
    for a, roles in (('alice', ['pm']), ('bob', ['pm']), ('carol', [])):
        assert admin.post('/api/users', json={'account': a, 'roles': roles}).status_code == 201
    with DOCX.open('rb') as d, XLSX.open('rb') as x:
        t = admin.post('/api/templates/import', data={'name': '股東會年報（114 年版）', 'report_type': 'agm'},
                       files={'docx': ('t.docx', d), 'xlsx': ('t.xlsx', x)})
    assert t.status_code == 201, t.text
    return {'admin': admin, 'alice': login('alice'), 'bob': login('bob'), 'carol': login('carol'), 'tid': t.json()['id']}


@pytest.fixture
def rep(world):
    r = world['alice'].post('/api/reports', json={'template_id': world['tid'], 'year': 2027, 'due_date': '2027-04-30'})
    assert r.status_code == 201, r.text
    return r.json()
