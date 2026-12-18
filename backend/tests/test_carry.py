"""沿用去年內容。"""
import pytest
from test_attachments import png


def P(t):
    return {'type': 'paragraph', 'content': [{'type': 'text', 'text': t}]}


def D(*c):
    return {'type': 'doc', 'content': list(c)}


def _secs(rep):
    return [(c['title'], s) for c in rep['chapters'] for s in c['sections']]


@pytest.fixture
def last_year(world, rep, raw, login):
    """2027 年報（alice）：第一節有文字和一張圖，定版 v1 後又修訂定版 v2（第一節改成「修訂後」）。"""
    admin, alice = world['admin'], world['alice']
    admin.post('/api/users', json={'account': 'boss', 'roles': []})
    admin.put('/api/users/alice', json={'manager': 'boss'})
    boss = login('boss')
    first = _secs(rep)[0][1]['id']
    img = alice.post(f'/api/sections/{first}/images', files={'file': ('組織圖.png', png(), 'image/png')}).json()

    def write(text):
        s = alice.get(f'/api/sections/{first}').json()
        doc = D(P(text), {'type': 'image', 'attrs': {'src': img['src'], 'alt': '組織圖.png', 'title': None}})
        assert alice.put(f'/api/sections/{first}/content', json={'base_ver': s['current_ver'], 'content': doc}).status_code == 200
        alice.post(f'/api/sections/{first}/submit', json={})
        alice.post(f'/api/sections/{first}/approve', json={})

    def freeze():
        cx = raw()
        cx.execute("update section set status='approved', approved_ver=current_ver where status in ('draft','frozen')")
        cx.commit()
        ed = alice.post(f'/api/reports/{rep["id"]}/submit', json={}).json()['editions'][0]
        assert boss.post(f'/api/editions/{ed["id"]}/approve', json={}).json()['status'] == 'frozen'

    write('去年的致股東報告書')
    freeze()
    alice.post(f'/api/reports/{rep["id"]}/revise', json={})
    alice.post(f'/api/sections/{first}/reopen', json={})
    write('修訂後的致股東報告書')
    freeze()
    # 修訂中又改了，但還沒定版：不能帶入這個版本
    alice.post(f'/api/reports/{rep["id"]}/revise', json={})
    alice.post(f'/api/sections/{first}/reopen', json={})
    s = alice.get(f'/api/sections/{first}').json()
    alice.put(f'/api/sections/{first}/content', json={'base_ver': s['current_ver'], 'content': D(P('還沒定版的修改'))})
    return {'rid': rep['id'], 'first': first, 'img': img}


def test_carry_forward(world, last_year, raw):
    alice, carol = world['alice'], world['carol']
    r = alice.post('/api/reports', json={'template_id': world['tid'], 'year': 2028, 'prev_report_id': last_year['rid']})
    assert r.status_code == 201, r.text
    new = r.json()
    c = new['carry']
    upload = [s for _, s in _secs(new) if s['kind'] == 'upload']
    assert c['edition'] == 'v2' and c['sections'] == len(_secs(new)) - len(upload) and c['missing'] == []
    first = _secs(new)[0][1]['id']
    s = alice.get(f'/api/sections/{first}').json()
    assert s['current_ver'] == 1 and s['prev_section_id'] == last_year['first']
    assert s['content']['content'][0] == P('修訂後的致股東報告書')                         # 最後一次定版的內容
    src = s['content']['content'][1]['attrs']['src']
    assert src == f'/api/sections/{first}/images/' + last_year['img']['src'][-64:]          # 圖片改成新節的網址
    assert alice.get(src).status_code == 200
    v = alice.get(f'/api/sections/{first}/versions').json()
    assert [(x['ver'], x['milestone']) for x in v] == [(1, 'carry')]
    # 上傳 Word 的節不帶
    up = alice.get(f'/api/sections/{upload[0]["id"]}').json()
    assert up['prev_section_id'] is None and alice.get(f'/api/sections/{upload[0]["id"]}/versions').json()[0]['milestone'] == 'template'
    # 與去年比較：一開始相同，修改後看得到差異
    d = alice.get(f'/api/sections/{first}/diff-prev').json()
    assert d['stats'] == {'insert': 0, 'delete': 0, 'change': 0} and 'v2' in d['a']['label']
    alice.put(f'/api/sections/{first}/content', json={'base_ver': 1, 'content': D(P('今年的致股東報告書'))})
    d = alice.get(f'/api/sections/{first}/diff-prev').json()
    assert d['stats']['change'] == 1 and d['b']['ver'] == 2
    assert alice.get(f'/api/sections/{upload[0]["id"]}/diff-prev').status_code == 404
    # 沿用的報告記下來源
    cx = raw()
    assert cx.execute('select prev_report_id from report where id=?', (new['id'],)).fetchone()[0] == last_year['rid']
    assert '"carry"' in cx.execute("select detail from audit_log where action='report_create' order by id desc").fetchone()[0]


def test_carry_checks(world, rep, last_year, login):
    alice, bob, admin = world['alice'], world['bob'], world['admin']
    tid = world['tid']
    # 別人的報告、同年度或較晚、沒定版過的、不同類型
    assert bob.post('/api/reports', json={'template_id': tid, 'year': 2028, 'prev_report_id': last_year['rid']}).json()['error'] == 'bad_prev'
    assert alice.post('/api/reports', json={'template_id': tid, 'year': 2026, 'prev_report_id': last_year['rid']}).json()['error'] == 'bad_prev'
    draft = alice.post('/api/reports', json={'template_id': tid, 'year': 2025}).json()
    r = alice.post('/api/reports', json={'template_id': tid, 'year': 2029, 'prev_report_id': draft['id']})
    assert r.json()['error'] == 'bad_prev' and '定版' in r.json()['message']
    assert alice.post('/api/reports', json={'template_id': tid, 'year': 2028, 'prev_report_id': 999}).json()['error'] == 'bad_prev'
    # 失敗時不會留下半份報告
    assert [x['year'] for x in alice.get('/api/reports').json()] == [2027, 2025]
    # admin 可以替專案經理用去年的報告建立
    r = admin.post('/api/reports', json={'template_id': tid, 'year': 2028, 'owner': 'alice', 'prev_report_id': last_year['rid']})
    assert r.status_code == 201 and r.json()['carry']['sections'] > 0


def test_carry_matching():
    from app.carry import match, norm
    assert norm('壹、 致股東 報告書') == norm('壹、致股東報告書') and norm('ＡＢＣ') == 'ABC'
    a = {'id': 1, 'kind': 'rich', 'content': D(P('a'))}
    b = {'id': 2, 'kind': 'rich', 'content': D(P('b'))}
    src = {'by_pair': {(norm('一、公司簡介'), norm('設立日期')): a}, 'by_title': {norm('設立日期'): a, norm('公司沿革'): b}}
    assert match(src, '一、公司簡介', {'title': '設立 日期', 'kind': 'rich'}) is a
    assert match(src, '二、改名的章', {'title': '公司沿革', 'kind': 'rich'}) is b         # 章名改了：節名唯一時仍對得上
    assert match(src, '一、公司簡介', {'title': '新增的節', 'kind': 'rich'}) is None
    assert match(src, '一、公司簡介', {'title': '設立日期', 'kind': 'upload'}) is None
