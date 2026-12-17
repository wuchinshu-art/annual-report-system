"""版本差異。"""
from app.diff import blocks, diff


def P(t):
    return {'type': 'paragraph', 'content': [{'type': 'text', 'text': t}]} if t else {'type': 'paragraph'}


def H(t, level=2):
    return {'type': 'heading', 'attrs': {'level': level}, 'content': [{'type': 'text', 'text': t}]}


def T(*rows):
    return {'type': 'table', 'content': [{'type': 'tableRow', 'content': [{'type': 'tableCell', 'content': [P(c)]} for c in r]} for r in rows]}


def D(*c):
    return {'type': 'doc', 'content': list(c)}


def test_blocks():
    doc = D(H('一、概況'), P('第一段'), P(''), {'type': 'bulletList', 'content': [{'type': 'listItem', 'content': [P('項目')]}]},
            T(['年度', '金額'], ['2026', '100']))
    assert blocks(doc) == [('h2', '一、概況'), ('p', '第一段'), ('li', '項目'), ('table', '表格（2 列）'),
                           ('row', '年度 │ 金額'), ('row', '2026 │ 100')]


def test_diff_ops():
    a = D(H('一、概況'), P('本公司營收成長 5%。'), P('將刪除的段落'), T(['年度', '金額'], ['2026', '100']))
    b = D(H('一、概況'), P('本公司營收成長 8%。'), T(['年度', '金額'], ['2026', '120']), P('新增的段落'))
    r = diff(a, b)
    ops = [(x['op'], x['kind']) for x in r['lines']]
    assert ('equal', 'h2') in ops and ('delete', 'p') in ops and ('insert', 'p') in ops
    ch = [x for x in r['lines'] if x['op'] == 'change']
    assert ch[0]['segs'] == [{'op': 'equal', 'text': '本公司營收成長 '}, {'op': 'delete', 'text': '5'},
                             {'op': 'insert', 'text': '8'}, {'op': 'equal', 'text': '%。'}]
    assert any(x['kind'] == 'row' for x in ch)                          # 表格列逐字比
    assert r['stats']['change'] == 2 and r['stats']['insert'] == 1 and r['stats']['delete'] == 1
    assert diff(a, a)['stats'] == {'insert': 0, 'delete': 0, 'change': 0}


def test_diff_api(world, rep):
    alice, carol, bob = world['alice'], world['carol'], world['bob']
    sid = rep['chapters'][0]['sections'][0]['id']
    alice.put(f'/api/sections/{sid}/assign', json={'writer': 'carol'})
    for text in ('第一版文字', '第二版文字'):
        cur = carol.get(f'/api/sections/{sid}').json()
        carol.put(f'/api/sections/{sid}/content', json={'base_ver': cur['current_ver'], 'content': D(P(text))})
    r = carol.get(f'/api/sections/{sid}/diff?a=2&b=3').json()
    assert r['a']['ver'] == 2 and r['b']['ver'] == 3
    assert r['lines'] == [{'op': 'change', 'kind': 'p', 'segs': [{'op': 'equal', 'text': '第'}, {'op': 'delete', 'text': '一'},
                                                                   {'op': 'insert', 'text': '二'}, {'op': 'equal', 'text': '版文字'}]}]
    assert carol.get(f'/api/sections/{sid}/diff?a=1&b=3').json()['stats']['delete'] > 0   # 範本版 → 第 3 版
    assert carol.get(f'/api/sections/{sid}/diff?a=2&b=99').status_code == 404
    assert carol.get(f'/api/sections/{sid}/versions/2').json()['content'] == D(P('第一版文字'))
    assert bob.get(f'/api/sections/{sid}/diff?a=2&b=3').status_code == 404
    assert world['admin'].get(f'/api/sections/{sid}/diff?a=2&b=3').status_code == 403   # admin 不看內容
