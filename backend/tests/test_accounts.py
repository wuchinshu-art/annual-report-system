"""帳號管理：只有 admin 建立的帳號能登入、本機密碼、強制改密碼、鎖定。"""
from fastapi.testclient import TestClient
from app.main import app


def _try(account, password=''):
    c = TestClient(app)
    return c, c.post('/api/auth/login', json={'account': account, 'password': password})


def test_unknown_account_cannot_login(world, raw):
    _, r = _try('mallory')
    assert r.status_code == 401
    assert raw().execute("select count(*) from app_user where account='mallory'").fetchone()[0] == 0
    assert raw().execute("select count(*) from audit_log where actor='mallory' and action='login_unknown'").fetchone()[0] == 1


def test_only_admin_manages_accounts(world):
    for who in ('alice', 'carol'):
        c = world[who]
        assert c.post('/api/users', json={'account': 'x1'}).status_code == 403
        assert c.put('/api/users/carol/password', json={'password': 'abcd1234'}).status_code == 403
        assert c.put('/api/users/carol', json={'active': False}).status_code == 403


def test_local_password_flow(world, raw):
    admin = world['admin']
    assert admin.post('/api/users', json={'account': 'dave', 'password': 'short'}).status_code == 400
    r = admin.post('/api/users', json={'account': 'dave', 'name': '戴夫', 'password': 'Start1234'})
    assert r.status_code == 201 and r.json()['has_password'] and r.json()['must_change_pw']
    assert 'password_hash' not in r.json()
    assert _try('dave', 'wrong999')[1].status_code == 401
    c, r = _try('dave', 'Start1234')
    assert r.status_code == 200 and r.json()['must_change_pw']
    # 改密碼之前，其他 API 一律擋
    assert c.get('/api/reports').status_code == 403
    assert c.get('/api/me').status_code == 200
    assert c.post('/api/me/password', json={'old_password': 'bad', 'new_password': 'Next5678x'}).status_code == 400
    assert c.post('/api/me/password', json={'old_password': 'Start1234', 'new_password': 'Start1234'}).status_code == 400
    r = c.post('/api/me/password', json={'old_password': 'Start1234', 'new_password': 'Next5678x'})
    assert r.status_code == 200 and not r.json()['must_change_pw']
    assert c.get('/api/reports').status_code == 200
    assert _try('dave', 'Start1234')[1].status_code == 401
    assert _try('dave', 'Next5678x')[1].status_code == 200
    # 密碼不進稽核紀錄
    details = ' '.join(d or '' for (d,) in raw().execute('select detail from audit_log'))
    assert 'Start1234' not in details and 'Next5678x' not in details and 'scrypt' not in details


def test_lockout_and_admin_reset(world):
    admin = world['admin']
    admin.post('/api/users', json={'account': 'erin', 'password': 'Start1234'})
    for _ in range(5):
        assert _try('erin', 'nope1234')[1].status_code == 401
    assert _try('erin', 'Start1234')[1].status_code == 401          # 鎖定中，對的密碼也不行
    u = next(x for x in admin.get('/api/users').json() if x['account'] == 'erin')
    assert u['locked_until']
    r = admin.put('/api/users/erin/password', json={'password': 'Reset1234'})
    assert r.status_code == 200 and r.json()['locked_until'] is None and r.json()['must_change_pw']
    assert _try('erin', 'Reset1234')[1].status_code == 200


def test_reset_logs_out_and_clear_reverts_to_ad(world):
    admin = world['admin']
    admin.post('/api/users', json={'account': 'fay', 'password': 'Start1234'})
    c, _ = _try('fay', 'Start1234')
    c.post('/api/me/password', json={'old_password': 'Start1234', 'new_password': 'Mine12345'})
    admin.put('/api/users/fay/password', json={'password': 'Reset1234'})
    assert c.get('/api/me').status_code == 401                       # 重設後原本的登入失效
    assert admin.put('/api/users/fay/password', json={'password': None}).json()['has_password'] is False
    assert _try('fay')[1].status_code == 200                         # 沒有本機密碼 → 走 AD（測試環境為開發模式）
    assert world['carol'].post('/api/me/password', json={'new_password': 'Abcd12345'}).status_code == 400


def test_deactivated_account_cannot_login(world):
    world['admin'].put('/api/users/carol', json={'active': False})
    assert world['carol'].get('/api/me').status_code == 401
    assert _try('carol')[1].status_code == 401


def test_admin_picks_non_pm_owner_grants_pm(world):
    admin = world['admin']
    assert 'pm' not in next(u for u in admin.get('/api/users').json() if u['account'] == 'carol')['roles']
    r = admin.post('/api/reports', json={'template_id': world['tid'], 'year': 2030, 'owner': 'carol'})
    assert r.status_code == 201 and r.json()['owner'] == 'carol'
    assert 'pm' in next(u for u in admin.get('/api/users').json() if u['account'] == 'carol')['roles']
    admin.post('/api/users', json={'account': 'gus'})
    assert admin.patch(f"/api/reports/{r.json()['id']}", json={'owner': 'gus'}).status_code == 200
    assert 'pm' in next(u for u in admin.get('/api/users').json() if u['account'] == 'gus')['roles']
    admin.put('/api/users/gus', json={'active': False})
    assert admin.patch(f"/api/reports/{r.json()['id']}", json={'owner': 'gus'}).status_code == 400
