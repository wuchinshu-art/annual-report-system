"""簽核路線管理（admin）與送審時套用。"""


def _setup(world, rep):
    admin, alice = world['admin'], world['alice']
    for a, d in (('dave', '財會部'), ('erin', '法務部'), ('cfo', '財會部')):
        assert admin.post('/api/users', json={'account': a, 'dept_code': d, 'roles': []}).status_code == 201
    secs = [s for c in rep['chapters'] for s in c['sections']]
    s1, s2 = secs[0], secs[1]
    for s, dept in ((s1, '財會部'), (s2, '法務部')):
        assert alice.put(f"/api/sections/{s['id']}/assign", json={'writer': 'carol', 'reviewer': 'dave', 'dept_code': dept}).status_code == 200
    return s1['id'], s2['id']


def test_only_admin(world):
    assert world['alice'].get('/api/flows').status_code == 403
    assert world['alice'].post('/api/flows', json={'report_type': 'agm', 'steps': ['$owner']}).status_code == 403
    r = world['admin'].get('/api/flows').json()
    assert r['flows'] == [] and r['default'] == ['$reviewer', '$owner']


def test_validation(world):
    admin = world['admin']
    assert admin.post('/api/flows', json={'report_type': 'nope', 'steps': ['$owner']}).status_code == 400
    assert admin.post('/api/flows', json={'report_type': 'agm', 'steps': []}).status_code == 400
    assert admin.post('/api/flows', json={'report_type': 'agm', 'steps': ['ghost']}).status_code == 400
    assert admin.post('/api/flows', json={'report_type': 'agm', 'steps': ['carol', 'Carol']}).status_code == 400
    assert admin.post('/api/flows', json={'report_type': 'agm', 'steps': ['$reviewer', '$owner']}).status_code == 201
    assert admin.post('/api/flows', json={'report_type': 'agm', 'dept_code': ' ', 'steps': ['$owner']}).status_code == 409  # 空白＝所有部門，已存在
    f = admin.post('/api/flows', json={'report_type': 'agm', 'dept_code': '財會部', 'steps': ['$owner']}).json()
    assert admin.put(f"/api/flows/{f['id']}", json={'report_type': 'agm', 'dept_code': None, 'steps': ['$owner']}).status_code == 409


def test_route_applied_and_preview(world, rep, login):
    admin, alice, carol = world['admin'], world['alice'], world['carol']
    s1, s2 = _setup(world, rep)
    assert carol.get(f'/api/sections/{s1}/route').json()['steps'] == [{'account': 'dave', 'name': 'dave'}, {'account': 'alice', 'name': 'alice'}]
    admin.post('/api/flows', json={'report_type': 'agm', 'steps': ['$reviewer', 'erin', '$owner']})
    f = admin.post('/api/flows', json={'report_type': 'agm', 'dept_code': '財會部', 'steps': ['$reviewer', 'CFO', '$owner']}).json()
    assert f['steps'] == ['$reviewer', 'cfo', '$owner'] and f['step_names'] == ['該節審稿人', 'cfo', '專案經理']
    assert [x['account'] for x in carol.get(f'/api/sections/{s1}/route').json()['steps']] == ['dave', 'cfo', 'alice']   # 部門路線
    assert [x['account'] for x in carol.get(f'/api/sections/{s2}/route').json()['steps']] == ['dave', 'erin', 'alice']  # 類型預設
    assert world['bob'].get(f'/api/sections/{s1}/route').status_code == 404
    carol.post(f'/api/sections/{s1}/submit', json={})
    # 改路線不影響已送審的
    admin.put(f"/api/flows/{f['id']}", json={'report_type': 'agm', 'dept_code': '財會部', 'steps': ['$owner']})
    login('dave').post(f'/api/sections/{s1}/approve', json={})
    assert alice.get(f'/api/sections/{s1}?meta_only=true').json()['approval']['assignee'] == 'cfo'
    # 停用帳號：清單標出問題，預覽回錯誤訊息
    admin.put(f"/api/flows/{f['id']}", json={'report_type': 'agm', 'dept_code': '財會部', 'steps': ['erin', '$owner']})
    admin.put('/api/users/erin', json={'active': False})
    fl = next(x for x in admin.get('/api/flows').json()['flows'] if x['id'] == f['id'])
    assert fl['problems'] == ['erin']
    assert '停用' in carol.get(f'/api/sections/{s2}/route').json()['error']
    acts = [a['action'] for a in admin.get('/api/audit').json()]
    assert 'flow_create' in acts and 'flow_update' in acts
    assert admin.delete(f"/api/flows/{f['id']}").status_code == 204
    assert admin.delete(f"/api/flows/{f['id']}").status_code == 404


def test_delete_type_removes_flows(world, raw):
    admin = world['admin']
    admin.post('/api/report-types', json={'code': 'board', 'name': '董事會報告'})
    admin.post('/api/flows', json={'report_type': 'board', 'steps': ['$owner']})
    assert admin.delete('/api/report-types/board').status_code == 204
    assert raw().execute('select count(*) from flow_def').fetchone()[0] == 0
