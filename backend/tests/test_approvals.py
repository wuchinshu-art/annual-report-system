"""章節簽核、加簽、代理、編輯鎖。"""
from datetime import date, timedelta
import pytest
from app import config


@pytest.fixture
def sec(world, rep):
    """第一節：carol 撰稿、dave 審稿，alice 是專案經理。"""
    admin = world['admin']
    for a in ('dave', 'erin', 'frank'):
        assert admin.post('/api/users', json={'account': a, 'roles': []}).status_code == 201
    sid = rep['chapters'][0]['sections'][0]['id']
    r = world['alice'].put(f'/api/sections/{sid}/assign', json={'writer': 'carol', 'reviewer': 'dave'})
    assert r.status_code == 200, r.text
    return sid


def _save(c, sid, text='內容'):
    s = c.get(f'/api/sections/{sid}').json()
    doc = {'type': 'doc', 'content': [{'type': 'paragraph', 'content': [{'type': 'text', 'text': text}]}]}
    return c.put(f'/api/sections/{sid}/content', json={'base_ver': s['current_ver'], 'content': doc})


def test_submit_approve_flow(world, login, sec):
    carol, alice = world['carol'], world['alice']
    dave = login('dave')
    assert _save(carol, sec).status_code == 200
    assert dave.get(f'/api/sections/{sec}').status_code == 200          # 審稿人看得到內容
    r = carol.post(f'/api/sections/{sec}/submit', json={'comment': '請審'})
    assert r.status_code == 200 and r.json()['status'] == 'submitted', r.text
    assert r.json()['approval']['assignee'] == 'dave'
    assert _save(carol, sec).status_code == 403                          # 送審中不能改
    assert carol.post(f'/api/sections/{sec}/approve', json={}).status_code == 403
    assert alice.post(f'/api/sections/{sec}/approve', json={}).status_code == 403   # 還沒輪到專案經理
    todo = dave.get('/api/inbox').json()['todo']
    assert [t['section_id'] for t in todo] == [sec]
    assert carol.get('/api/inbox').json()['submitted'][0]['assignee'] == 'dave'
    assert dave.post(f'/api/sections/{sec}/approve', json={'comment': 'OK'}).json()['approval']['assignee'] == 'alice'
    r = alice.post(f'/api/sections/{sec}/approve', json={})
    assert r.json()['status'] == 'approved' and r.json()['approved_ver'] == 2 and r.json()['approval'] is None
    h = carol.get(f'/api/sections/{sec}/approvals').json()
    assert h[0]['status'] == 'approved' and h[0]['note'] == '請審' and [s['action'] for s in h[0]['steps']] == ['approve', 'approve']
    # 重新開放：只有專案經理
    assert carol.post(f'/api/sections/{sec}/reopen', json={}).status_code == 403
    assert alice.post(f'/api/sections/{sec}/reopen', json={}).json()['status'] == 'draft'
    assert _save(carol, sec, '改').status_code == 200
    acts = {a['action'] for a in world['admin'].get('/api/audit').json()}
    assert {'section_submit', 'section_approve', 'section_reopen'} <= acts


def test_return_and_withdraw(world, login, sec):
    carol, alice = world['carol'], world['alice']
    dave = login('dave')
    carol.post(f'/api/sections/{sec}/submit', json={})
    assert dave.post(f'/api/sections/{sec}/return', json={}).status_code == 400    # 退回要寫原因
    r = dave.post(f'/api/sections/{sec}/return', json={'comment': '數字有誤'})
    assert r.json()['status'] == 'draft'
    assert dave.get('/api/inbox').json()['todo'] == []
    # 再送一次，送審人抽回
    assert carol.post(f'/api/sections/{sec}/submit', json={}).status_code == 200
    assert dave.post(f'/api/sections/{sec}/withdraw', json={}).status_code == 403
    assert carol.post(f'/api/sections/{sec}/withdraw', json={}).json()['status'] == 'draft'
    h = alice.get(f'/api/sections/{sec}/approvals').json()
    assert [a['status'] for a in h] == ['cancelled', 'returned'] and h[1]['steps'][0]['comment'] == '數字有誤'


def test_extra_approver(world, login, sec):
    carol, alice = world['carol'], world['alice']
    dave, erin = login('dave'), login('erin')
    carol.post(f'/api/sections/{sec}/submit', json={})
    assert erin.get(f'/api/sections/{sec}').status_code == 404           # 不相關的人看不到
    r = dave.post(f'/api/sections/{sec}/extra', json={'account': 'erin', 'comment': '請法務確認'})
    assert r.json()['approval']['assignee'] == 'erin'
    assert erin.get(f'/api/sections/{sec}').status_code == 200           # 輪到加簽人時看得到內容
    assert dave.post(f'/api/sections/{sec}/approve', json={}).status_code == 403
    erin.post(f'/api/sections/{sec}/approve', json={})
    assert dave.post(f'/api/sections/{sec}/approve', json={}).json()['approval']['assignee'] == 'alice'
    steps = alice.get(f'/api/sections/{sec}/approvals').json()[0]['steps']
    assert [(s['assignee'], s['kind']) for s in steps] == [('erin', 'extra'), ('dave', 'normal'), ('alice', 'normal')]


def test_proxy(world, login, sec):
    carol, admin = world['carol'], world['admin']
    dave, frank = login('dave'), login('frank')
    today = date.today()
    assert dave.post('/api/proxies', json={'proxy_account': 'dave', 'start_date': str(today), 'end_date': str(today)}).status_code == 400
    assert frank.post('/api/proxies', json={'account': 'dave', 'proxy_account': 'frank', 'start_date': str(today),
                                            'end_date': str(today)}).status_code == 403
    r = dave.post('/api/proxies', json={'proxy_account': 'frank', 'start_date': str(today), 'end_date': str(today)})
    assert r.status_code == 201
    assert frank.get('/api/proxies').json()['for_others'][0]['account'] == 'dave'
    assert frank.get('/api/proxies').json()['for_others'][0]['end_date'] == str(today)
    carol.post(f'/api/sections/{sec}/submit', json={})
    todo = frank.get('/api/inbox').json()['todo']
    assert todo[0]['proxy_for'] == 'dave'
    assert frank.post(f'/api/sections/{sec}/approve', json={}).status_code == 200
    step = carol.get(f'/api/sections/{sec}/approvals').json()[0]['steps'][0]
    assert step['acted_by'] == 'frank' and step['proxy_for'] == 'dave'
    # 未來才開始的代理不生效
    pid = r.json()['id']
    assert dave.delete(f'/api/proxies/{pid}').status_code == 200
    later = str(today + timedelta(days=3))
    admin.post('/api/proxies', json={'account': 'alice', 'proxy_account': 'frank', 'start_date': later, 'end_date': later})
    assert frank.post(f'/api/sections/{sec}/approve', json={}).status_code == 404     # 現在看不到這份報告


def test_route_skips_self_and_needs_active(world, login, sec):
    alice, carol = world['alice'], world['carol']
    alice.put(f'/api/sections/{sec}/assign', json={'reviewer': 'carol'})
    r = carol.post(f'/api/sections/{sec}/submit', json={})                 # 撰稿人自己也是審稿人：直接到專案經理
    assert r.json()['approval']['assignee'] == 'alice'


def test_edit_lock(world, login, sec, raw):
    carol, alice = world['carol'], world['alice']
    r = carol.post(f'/api/sections/{sec}/lock')
    assert r.status_code == 200 and r.json()['lock']['mine']
    s = alice.get(f'/api/sections/{sec}').json()
    assert s['lock']['by'] == 'carol' and not s['lock']['mine']
    assert alice.post(f'/api/sections/{sec}/lock').status_code == 423
    assert _save(alice, sec).status_code == 423
    assert alice.post(f'/api/sections/{sec}/submit', json={}).status_code == 423
    assert _save(carol, sec).status_code == 200
    # 專案經理強制解除
    assert alice.delete(f'/api/sections/{sec}/lock').json()['lock'] is None
    assert _save(alice, sec, 'PM 改').status_code == 200                  # 存檔順便取得鎖
    assert _save(carol, sec, 'carol 改').status_code == 423
    # 鎖逾時自動失效
    cx = raw()
    cx.execute("update section set lock_at='2000-01-01T00:00:00+00:00' where id=?", (sec,))
    cx.commit()
    assert _save(carol, sec, 'carol 改').status_code == 200
    assert carol.delete(f'/api/sections/{sec}/lock').json()['lock'] is None
    acts = [a['action'] for a in world['admin'].get('/api/audit').json()]
    assert 'section_unlock_force' in acts and 'section_lock' in acts


def test_lock_released_on_submit(world, sec):
    carol, alice = world['carol'], world['alice']
    carol.post(f'/api/sections/{sec}/lock')
    carol.post(f'/api/sections/{sec}/submit', json={})
    assert alice.get(f'/api/sections/{sec}').json()['lock'] is None
    assert config.LOCK_TTL_MIN > 0


def test_flow_def_route(world, login, sec, raw):
    cx = raw()
    cx.execute("""insert into flow_def(report_type,scope,dept_code,steps) values('agm','section',null,'["$reviewer","erin","$owner"]')""")
    cx.commit()
    carol, dave, erin = world['carol'], login('dave'), login('erin')
    carol.post(f'/api/sections/{sec}/submit', json={})
    dave.post(f'/api/sections/{sec}/approve', json={})
    assert erin.post(f'/api/sections/{sec}/approve', json={}).json()['approval']['assignee'] == 'alice'


def test_delete_report_cleans_approvals(world, sec, rep, raw):
    world['carol'].post(f'/api/sections/{sec}/submit', json={})
    assert world['admin'].delete(f"/api/reports/{rep['id']}").status_code == 200
    assert raw().execute('select count(*) from approval').fetchone()[0] == 0
