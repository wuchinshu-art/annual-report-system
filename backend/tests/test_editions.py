"""整本核定與定版。"""
import io, json, zipfile
from datetime import date, timedelta
import pytest


def _sids(rep):
    return [s['id'] for c in rep['chapters'] for s in c['sections']]


@pytest.fixture
def ready(world, rep, raw, login):
    """alice（專案經理）的主管是 boss；第一節走完真的章節簽核，其餘各節直接標成已核可。"""
    admin, alice = world['admin'], world['alice']
    for a in ('boss', 'cfo'):
        assert admin.post('/api/users', json={'account': a, 'roles': []}).status_code == 201
    assert admin.put('/api/users/alice', json={'manager': 'boss'}).status_code == 200
    first, *rest = _sids(rep)
    s = alice.get(f'/api/sections/{first}').json()
    doc = {'type': 'doc', 'content': [{'type': 'paragraph', 'content': [{'type': 'text', 'text': '致股東報告書（核可版）'}]}]}
    assert alice.put(f'/api/sections/{first}/content', json={'base_ver': s['current_ver'], 'content': doc}).status_code == 200
    assert alice.post(f'/api/sections/{first}/submit', json={}).status_code == 200      # 沒有審稿人：專案經理自己核可
    assert alice.post(f'/api/sections/{first}/approve', json={}).json()['status'] == 'approved'
    cx = raw()
    cx.executemany("update section set status='approved', approved_ver=current_ver where id=?", [(i,) for i in rest])
    cx.commit()
    return {'rid': rep['id'], 'first': first, 'boss': login('boss'), 'cfo': login('cfo')}


def test_not_ready(world, rep, raw):
    alice = world['alice']
    world['admin'].post('/api/users', json={'account': 'boss', 'roles': []})
    world['admin'].put('/api/users/alice', json={'manager': 'boss'})
    e = alice.get(f'/api/reports/{rep["id"]}/editions').json()
    assert len(e['not_ready']) == len(_sids(rep)) and e['route']['steps'][0]['account'] == 'boss'
    r = alice.post(f'/api/reports/{rep["id"]}/submit', json={})
    assert r.status_code == 409 and r.json()['error'] == 'not_ready'
    # 核可後又重新開放修改的節也算還沒好
    cx = raw()
    cx.execute("update section set status='approved', approved_ver=current_ver")
    cx.commit()
    sid = _sids(rep)[0]
    assert alice.post(f'/api/sections/{sid}/reopen', json={}).status_code == 200
    assert [x['code'] for x in alice.get(f'/api/reports/{rep["id"]}/editions').json()['not_ready']] == [rep['chapters'][0]['sections'][0]['code']]


def test_route_needs_manager(world, rep, raw):
    alice = world['alice']
    cx = raw()
    cx.execute("update section set status='approved', approved_ver=current_ver")
    cx.commit()
    e = alice.get(f'/api/reports/{rep["id"]}/editions').json()
    assert '主管' in e['route']['error']
    r = alice.post(f'/api/reports/{rep["id"]}/submit', json={})
    assert r.status_code == 400 and r.json()['error'] == 'bad_route'
    # admin 設了整本核定路線就不需要主管
    world['admin'].post('/api/users', json={'account': 'chair', 'roles': []})
    f = world['admin'].post('/api/flows', json={'scope': 'edition', 'report_type': 'agm', 'steps': ['$owner', 'chair']})
    assert f.status_code == 201, f.text
    assert [s['account'] for s in alice.get(f'/api/reports/{rep["id"]}/editions').json()['route']['steps']] == ['chair']  # 專案經理自己是第一關：跳過


def test_submit_approve_freeze(world, ready, raw, login):
    alice, carol, admin, boss, cfo = world['alice'], world['carol'], world['admin'], ready['boss'], ready['cfo']
    rid = ready['rid']
    r = alice.post(f'/api/reports/{rid}/submit', json={'comment': '請核定'})
    assert r.status_code == 200, r.text
    e = r.json()
    ed = e['editions'][0]
    assert ed['label'] == 'v1' and not ed['frozen_at'] and e['current']['assignee'] == 'boss'
    rep = alice.get(f'/api/reports/{rid}').json()
    assert rep['status'] == 'approving' and not rep['can']['submit'] and rep['can']['withdraw']
    # 核定中：各節不能再改、不能重新開放
    first = ready['first']
    assert not alice.get(f'/api/sections/{first}').json()['can']['reopen']
    assert alice.post(f'/api/sections/{first}/reopen', json={}).status_code == 403
    # 正式版 Word：沒有草稿頁首、內容是核可版
    doc = alice.get(f'/api/editions/{ed["id"]}/document.docx')
    assert doc.status_code == 200
    xml = b''.join(zipfile.ZipFile(io.BytesIO(doc.content)).read(n) for n in zipfile.ZipFile(io.BytesIO(doc.content)).namelist() if n.startswith('word/header'))
    assert '草稿'.encode() not in xml
    assert '致股東報告書（核可版）'.encode() in zipfile.ZipFile(io.BytesIO(doc.content)).read('word/document.xml')

    # 主管：待簽裡看得到、看得到報告結構、能下載，但不能讀章節內容
    box = boss.get('/api/inbox').json()
    assert [(x['report_id'], x['label']) for x in box['reports']] == [(rid, 'v1')]
    assert boss.get(f'/api/reports/{rid}').status_code == 200
    assert boss.get(f'/api/editions/{ed["id"]}/document.docx').status_code == 200
    assert boss.get(f'/api/sections/{first}').status_code == 403
    assert cfo.get(f'/api/editions/{ed["id"]}/document.docx').status_code == 404
    assert admin.get(f'/api/editions/{ed["id"]}/document.docx').status_code == 403
    assert alice.post(f'/api/editions/{ed["id"]}/approve', json={}).status_code == 403   # 專案經理不是這一關

    # 加簽給財務長 → 財務長核可 → 回到主管 → 主管核可＝定版
    assert boss.post(f'/api/editions/{ed["id"]}/extra', json={'account': 'cfo', 'comment': '請先看財報'}).status_code == 200
    assert boss.post(f'/api/editions/{ed["id"]}/approve', json={}).status_code == 404     # 加簽期間不是目前關卡（同章節簽核）
    assert cfo.post(f'/api/editions/{ed["id"]}/approve', json={'comment': 'OK'}).json()['status'] == 'approving'
    r = boss.post(f'/api/editions/{ed["id"]}/approve', json={'comment': '同意'})
    assert r.status_code == 200 and r.json()['status'] == 'frozen'
    rep = alice.get(f'/api/reports/{rid}').json()
    assert rep['status'] == 'frozen' and rep['progress']['frozen'] == len(_sids(rep))
    assert not rep['can']['submit'] and not rep['can']['delete']
    e = alice.get(f'/api/reports/{rid}/editions').json()
    assert e['editions'][0]['frozen_at'] and e['current'] is None
    steps = e['editions'][0]['approvals'][0]['steps']
    assert [(s['assignee'], s['kind'], s['action']) for s in steps] == [('cfo', 'extra', 'approve'), ('boss', 'normal', 'approve')]
    assert cfo.get(f'/api/editions/{ed["id"]}/document.docx').status_code == 200          # 簽過的人之後仍可下載
    # 定版後：節不能改、不能附檔、版次不能動
    s = carol.get(f'/api/sections/{first}')
    assert alice.get(f'/api/sections/{first}').json()['status'] == 'frozen'
    assert alice.post(f'/api/sections/{first}/attachments', files={'file': ('a.pdf', b'%PDF', 'application/pdf')}).status_code == 403
    cx = raw()
    with pytest.raises(Exception, match='edition frozen'):
        cx.execute("update edition set label='x' where id=?", (ed['id'],))
    cx.rollback()
    acts = [a for (a,) in cx.execute("select action from audit_log where action like 'edition_%' or action in ('report_submit') order by id")]
    assert acts == ['report_submit', 'edition_extra', 'edition_approve', 'edition_approve']
    assert alice.delete(f'/api/reports/{rid}').status_code == 403


def test_return_and_withdraw(world, ready, raw):
    alice, boss = world['alice'], ready['boss']
    rid = ready['rid']
    ed = alice.post(f'/api/reports/{rid}/submit', json={}).json()['editions'][0]
    assert boss.post(f'/api/editions/{ed["id"]}/return', json={}).json()['error'] == 'comment_required'
    r = boss.post(f'/api/editions/{ed["id"]}/return', json={'comment': '第一章要改'})
    assert r.json()['status'] == 'drafting'
    assert boss.get(f'/api/reports/{rid}').status_code == 404                              # 退回後主管就看不到了
    # 專案經理重新開放要改的節；改完核可後再送
    first = ready['first']
    assert alice.post(f'/api/sections/{first}/reopen', json={}).status_code == 200
    assert alice.post(f'/api/reports/{rid}/submit', json={}).status_code == 409
    assert alice.post(f'/api/sections/{first}/submit', json={}).status_code == 200
    assert alice.post(f'/api/sections/{first}/approve', json={}).status_code == 200
    e = alice.post(f'/api/reports/{rid}/submit', json={}).json()
    assert [x['label'] for x in e['editions']] == ['v2', 'v1']
    # 抽回
    assert world['carol'].post(f'/api/reports/{rid}/withdraw', json={}).status_code in (403, 404)
    assert alice.post(f'/api/reports/{rid}/withdraw', json={'comment': '再檢查'}).status_code == 200
    assert alice.get(f'/api/reports/{rid}').json()['status'] == 'drafting'
    assert boss.get('/api/inbox').json()['reports'] == []
    statuses = [a['status'] for x in alice.get(f'/api/reports/{rid}/editions').json()['editions'] for a in x['approvals']]
    assert statuses == ['cancelled', 'returned']
    # 草稿階段的報告（有退回過的版次）可以刪除
    assert alice.delete(f'/api/reports/{rid}').status_code == 200


def test_proxy(world, ready, login):
    alice, boss = world['alice'], ready['boss']
    world['admin'].post('/api/users', json={'account': 'vice', 'roles': []})
    today = date.today()
    assert boss.post('/api/proxies', json={'proxy_account': 'vice', 'start_date': today.isoformat(),
                                           'end_date': (today + timedelta(days=3)).isoformat()}).status_code == 201
    vice = login('vice')
    ed = alice.post(f'/api/reports/{ready["rid"]}/submit', json={}).json()['editions'][0]
    box = vice.get('/api/inbox').json()['reports']
    assert box[0]['proxy_for'] == 'boss'
    cur = vice.get(f'/api/reports/{ready["rid"]}/editions').json()['current']
    assert cur['can_approve'] and cur['proxy_for'] == 'boss'
    assert vice.post(f'/api/editions/{ed["id"]}/approve', json={}).json()['status'] == 'frozen'
    st = alice.get(f'/api/reports/{ready["rid"]}/editions').json()['editions'][0]['approvals'][0]['steps'][0]
    assert (st['acted_by'], st['proxy_for']) == ('vice', 'boss')


def test_edition_flows_admin(world):
    admin = world['admin']
    assert admin.post('/api/flows', json={'scope': 'edition', 'report_type': 'agm', 'dept_code': '財會部', 'steps': ['$owner']}).json()['error'] == 'bad_dept'
    assert admin.post('/api/flows', json={'scope': 'edition', 'report_type': 'agm', 'steps': ['$reviewer']}).json()['error'] == 'bad_steps'
    assert admin.post('/api/flows', json={'scope': 'section', 'report_type': 'agm', 'steps': ['$owner_manager']}).json()['error'] == 'bad_steps'
    f = admin.post('/api/flows', json={'scope': 'edition', 'report_type': 'agm', 'steps': ['$owner_manager']})
    assert f.status_code == 201 and f.json()['step_names'] == ['專案經理的主管']
    assert admin.post('/api/flows', json={'scope': 'edition', 'report_type': 'agm', 'steps': ['$owner']}).status_code == 409
    # 同類型可以同時有「章節（所有部門）」與「整本核定」路線
    assert admin.post('/api/flows', json={'report_type': 'agm', 'steps': ['$owner']}).status_code == 201
    ls = admin.get('/api/flows').json()
    assert sorted(x['scope'] for x in ls['flows']) == ['edition', 'section'] and ls['edition_default'] == ['$owner_manager']
    r = admin.put(f'/api/flows/{f.json()["id"]}', json={'scope': 'section', 'report_type': 'agm', 'steps': ['$owner']})
    assert r.status_code == 200 and r.json()['scope'] == 'edition'                         # 種類不能改
