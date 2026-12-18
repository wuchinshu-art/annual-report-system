"""修訂版：定版後開始修訂、只重新開放要改的節、再核定成 v2；取消修訂。"""
import io, zipfile
import pytest


def _sids(rep):
    return [s['id'] for c in rep['chapters'] for s in c['sections']]


def _text(c, sid, text):
    s = c.get(f'/api/sections/{sid}').json()
    doc = {'type': 'doc', 'content': [{'type': 'paragraph', 'content': [{'type': 'text', 'text': text}]}]}
    return c.put(f'/api/sections/{sid}/content', json={'base_ver': s['current_ver'], 'content': doc})


@pytest.fixture
def frozen(world, rep, raw, login):
    """已定版 v1 的報告：第一節內容「第一版」，alice 的主管 boss 核定。"""
    admin, alice = world['admin'], world['alice']
    admin.post('/api/users', json={'account': 'boss', 'roles': []})
    admin.put('/api/users/alice', json={'manager': 'boss'})
    first = _sids(rep)[0]
    assert _text(alice, first, '第一版內容').status_code == 200
    alice.post(f'/api/sections/{first}/submit', json={})
    alice.post(f'/api/sections/{first}/approve', json={})
    cx = raw()
    cx.execute("update section set status='approved', approved_ver=current_ver where status='draft'")
    cx.commit()
    boss = login('boss')
    ed = alice.post(f'/api/reports/{rep["id"]}/submit', json={}).json()['editions'][0]
    assert boss.post(f'/api/editions/{ed["id"]}/approve', json={}).json()['status'] == 'frozen'
    return {'rid': rep['id'], 'first': first, 'second': _sids(rep)[1], 'boss': boss, 'v1': ed['id']}


def _doc_text(c, eid):
    return zipfile.ZipFile(io.BytesIO(c.get(f'/api/editions/{eid}/document.docx').content)).read('word/document.xml').decode()


def test_revision_cycle(world, frozen, raw):
    alice, carol, boss, rid = world['alice'], world['carol'], frozen['boss'], frozen['rid']
    first = frozen['first']
    rep = alice.get(f'/api/reports/{rid}').json()
    assert rep['can']['revise'] and not rep['can']['submit']
    assert carol.post(f'/api/reports/{rid}/revise', json={}).status_code == 404
    assert alice.post(f'/api/sections/{first}/reopen', json={}).status_code == 403          # 還沒開始修訂

    r = alice.post(f'/api/reports/{rid}/revise', json={'comment': '更正第一章數字'})
    assert r.status_code == 200, r.text
    rep = alice.get(f'/api/reports/{rid}').json()
    assert rep['status'] == 'revising' and rep['can']['submit'] and rep['can']['cancel_revision']
    assert alice.get(f'/api/sections/{first}').json()['status'] == 'frozen'                # 各節仍凍結
    assert alice.get(f'/api/reports/{rid}/editions').json()['not_ready'] == []               # 沒改的節算好了

    # 只重新開放第一節，撰稿人改完再核可
    assert alice.post(f'/api/sections/{first}/reopen', json={}).status_code == 200
    assert alice.get(f'/api/sections/{frozen["second"]}').json()['can']['edit'] is False
    assert _text(alice, first, '修訂後內容').status_code == 200
    e = alice.get(f'/api/reports/{rid}/editions').json()
    assert len(e['not_ready']) == 1
    alice.post(f'/api/sections/{first}/submit', json={})
    alice.post(f'/api/sections/{first}/approve', json={})
    assert alice.post(f'/api/reports/{rid}/revise/cancel').status_code == 409               # 已經改過：不能取消

    ed = alice.post(f'/api/reports/{rid}/submit', json={}).json()['editions'][0]
    assert ed['label'] == 'v2'
    assert boss.post(f'/api/editions/{ed["id"]}/approve', json={}).json()['status'] == 'frozen'
    assert '修訂後內容' in _doc_text(alice, ed['id']) and '第一版內容' in _doc_text(alice, frozen['v1'])   # 舊定版保留
    e = alice.get(f'/api/reports/{rid}/editions').json()
    assert [(x['label'], bool(x['frozen_at'])) for x in e['editions']] == [('v2', True), ('v1', True)]
    assert all(x['status'] == 'frozen' for c in alice.get(f'/api/reports/{rid}').json()['chapters'] for x in c['sections'])
    cx = raw()
    assert [a for (a,) in cx.execute("select action from audit_log where action like 'report_revise%'")] == ['report_revise']


def test_revision_returned_goes_back_to_revising(world, frozen):
    alice, boss, rid = world['alice'], frozen['boss'], frozen['rid']
    alice.post(f'/api/reports/{rid}/revise', json={})
    ed = alice.post(f'/api/reports/{rid}/submit', json={}).json()['editions'][0]            # 沒改任何節也可以再送（例如只是重出檔案）
    boss.post(f'/api/editions/{ed["id"]}/return', json={'comment': '再改'})
    assert alice.get(f'/api/reports/{rid}').json()['status'] == 'revising'
    ed = alice.post(f'/api/reports/{rid}/submit', json={}).json()['editions'][0]
    alice.post(f'/api/reports/{rid}/withdraw', json={})
    assert alice.get(f'/api/reports/{rid}').json()['status'] == 'revising'


def test_cancel_revision(world, frozen):
    alice, rid, first = world['alice'], frozen['rid'], frozen['first']
    alice.post(f'/api/reports/{rid}/revise', json={})
    assert alice.post(f'/api/reports/{rid}/revise/cancel').status_code == 200
    rep = alice.get(f'/api/reports/{rid}').json()
    assert rep['status'] == 'frozen' and rep['can']['revise']
    # 重新開放後即使沒改內容，也要核可回來才能取消
    alice.post(f'/api/reports/{rid}/revise', json={})
    alice.post(f'/api/sections/{first}/reopen', json={})
    r = alice.post(f'/api/reports/{rid}/revise/cancel')
    assert r.status_code == 409 and r.json()['error'] == 'changed'
    alice.post(f'/api/sections/{first}/submit', json={})
    alice.post(f'/api/sections/{first}/approve', json={})
    assert alice.post(f'/api/reports/{rid}/revise/cancel').status_code == 200
    assert alice.get(f'/api/sections/{first}').json()['status'] == 'frozen'
