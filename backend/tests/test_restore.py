"""版本還原：舊版內容存成新的一版，不改寫歷史。"""
import json


def P(t):
    return {'type': 'paragraph', 'content': [{'type': 'text', 'text': t}]}


def D(*c):
    return {'type': 'doc', 'content': list(c)}


def _setup(world, rep):
    alice, carol = world['alice'], world['carol']
    sid = rep['chapters'][0]['sections'][0]['id']
    alice.put(f'/api/sections/{sid}/assign', json={'writer': 'carol'})
    for text in ('第一版文字', '第二版文字'):
        cur = carol.get(f'/api/sections/{sid}').json()
        assert carol.put(f'/api/sections/{sid}/content', json={'base_ver': cur['current_ver'], 'content': D(P(text))}).json()['changed']
    return sid                                                       # v1 範本、v2、v3


def test_restore(world, rep, raw):
    carol = world['carol']
    sid = _setup(world, rep)
    r = carol.post(f'/api/sections/{sid}/restore', json={'ver': 2, 'base_ver': 3})
    assert r.status_code == 200 and r.json() == {'ver': 4, 'changed': True}, r.text
    s = carol.get(f'/api/sections/{sid}').json()
    assert s['current_ver'] == 4 and s['content'] == D(P('第一版文字'))
    v = carol.get(f'/api/sections/{sid}/versions').json()
    assert [(x['ver'], x['milestone'], x['restored_from']) for x in v[:2]] == [(4, 'restore', 2), (3, 'manual', None)]
    assert carol.get(f'/api/sections/{sid}/versions/3').json()['content'] == D(P('第二版文字'))     # 歷史不變
    assert carol.get(f'/api/sections/{sid}/diff?a=2&b=4').json()['stats'] == {'insert': 0, 'delete': 0, 'change': 0}
    # 與目前內容相同：不產生新版本
    assert carol.post(f'/api/sections/{sid}/restore', json={'ver': 2, 'base_ver': 4}).json() == {'ver': 4, 'changed': False}
    # 再還原回範本版也可以
    assert carol.post(f'/api/sections/{sid}/restore', json={'ver': 1, 'base_ver': 4}).json()['ver'] == 5
    cx = raw()
    logs = cx.execute("select detail from audit_log where action='section_restore' order by id").fetchall()
    assert len(logs) == 2 and json.loads(logs[0][0]) == {'ver': 4, 'from': 2}


def test_restore_checks(world, rep, login):
    carol, bob, admin = world['carol'], world['bob'], world['admin']
    sid = _setup(world, rep)
    assert carol.post(f'/api/sections/{sid}/restore', json={'ver': 2, 'base_ver': 2}).status_code == 409    # 不是最新版
    assert carol.post(f'/api/sections/{sid}/restore', json={'ver': 99, 'base_ver': 3}).status_code == 404
    assert bob.post(f'/api/sections/{sid}/restore', json={'ver': 2, 'base_ver': 3}).status_code == 404      # 別人的報告
    assert admin.post(f'/api/sections/{sid}/restore', json={'ver': 2, 'base_ver': 3}).status_code == 403    # admin 不編內容
    # 別人持有編輯鎖
    carol.delete(f'/api/sections/{sid}/lock')
    assert world['alice'].post(f'/api/sections/{sid}/lock').status_code == 200
    assert carol.post(f'/api/sections/{sid}/restore', json={'ver': 2, 'base_ver': 3}).status_code == 423
    world['alice'].delete(f'/api/sections/{sid}/lock')
    # 送審中不能還原
    assert carol.post(f'/api/sections/{sid}/submit', json={}).status_code == 200
    assert carol.post(f'/api/sections/{sid}/restore', json={'ver': 2, 'base_ver': 3}).status_code == 403
    assert carol.get(f'/api/sections/{sid}').json()['current_ver'] == 3


def test_pm_restore(world, rep):
    sid = _setup(world, rep)
    world['carol'].delete(f'/api/sections/{sid}/lock')
    r = world['alice'].post(f'/api/sections/{sid}/restore', json={'ver': 2, 'base_ver': 3})
    assert r.status_code == 200 and r.json()['ver'] == 4
    assert world['carol'].get(f'/api/sections/{sid}/versions').json()[0]['created_by'] == 'alice'
