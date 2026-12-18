"""上傳 Word 的節：原檔保存、文字預覽、版本與還原、權限、匯出時原樣嵌入。"""
import io, json, zipfile
from docx import Document
from lxml import etree
from docx.shared import Inches
from app import config
from app.section_files import preview


def make_docx(*paras, table=None):
    d = Document()
    d.add_heading('合併資產負債表', level=1)
    for p in paras:
        d.add_paragraph(p)
    if table:
        t = d.add_table(rows=len(table), cols=len(table[0]))
        for i, r in enumerate(table):
            for j, v in enumerate(r):
                t.cell(i, j).text = v
        t.cell(0, 0).merge(t.cell(0, 1))
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _upsec(rep):
    return next(s['id'] for c in rep['chapters'] for s in c['sections'] if s['kind'] == 'upload')


def _up(c, sid, data, base, name='財報.docx'):
    return c.post(f'/api/sections/{sid}/upload', data={'base_ver': str(base)},
                  files={'file': (name, data, 'application/octet-stream')})


def test_preview(tmp_path):
    p = tmp_path / 'f.docx'
    p.write_bytes(make_docx('單位：新台幣千元', '', table=[['項目', '', '金額'], ['現金', '100', '200']]))
    doc = preview(p)
    kinds = [n['type'] for n in doc['content']]
    assert kinds == ['heading', 'paragraph', 'table']                     # 空段落略過
    assert doc['content'][0]['content'][0]['text'] == '合併資產負債表'
    row0 = doc['content'][2]['content'][0]['content']
    assert row0[0]['attrs'] == {'colspan': 2} and len(row0) == 2           # 合併儲存格


def test_upload_flow(world, rep, raw):
    alice, carol = world['alice'], world['carol']
    sid = _upsec(rep)
    alice.put(f'/api/sections/{sid}/assign', json={'writer': 'carol'})
    s = carol.get(f'/api/sections/{sid}').json()
    assert s['kind'] == 'upload' and s['file'] is None and s['current_ver'] == 1
    # 上傳類的節不能線上編輯
    r = carol.put(f'/api/sections/{sid}/content', json={'base_ver': 1, 'content': {'type': 'doc', 'content': []}})
    assert r.status_code == 400 and r.json()['error'] == 'upload_section'

    v1 = make_docx('第一版財報', table=[['項目', '', '金額'], ['現金', '100', '200']])
    r = _up(carol, sid, v1, 1)
    assert r.status_code == 200 and r.json() == {'ver': 2, 'changed': True}, r.text
    s = carol.get(f'/api/sections/{sid}').json()
    assert s['file'] == {'name': '財報.docx', 'size': len(v1)}
    assert any(n['type'] == 'table' for n in s['content']['content'])
    assert carol.get(f'/api/sections/{sid}/file').content == v1
    assert _up(carol, sid, v1, 2).json() == {'ver': 2, 'changed': False}      # 同一個檔案不產生新版

    v2 = make_docx('第二版財報')
    assert _up(carol, sid, v2, 2, '財報-修正.docx').json()['ver'] == 3
    assert _up(carol, sid, v2, 2).status_code == 409                          # 不是最新版
    vs = carol.get(f'/api/sections/{sid}/versions').json()
    assert [(v['ver'], v['file_name']) for v in vs] == [(3, '財報-修正.docx'), (2, '財報.docx'), (1, None)]
    assert carol.get(f'/api/sections/{sid}/file?ver=2').content == v1
    assert carol.get(f'/api/sections/{sid}/file?ver=1').status_code == 404
    assert carol.get(f'/api/sections/{sid}/diff?a=2&b=3').json()['stats']['change'] >= 1

    # 還原：連同檔案一起回到 v2
    assert carol.post(f'/api/sections/{sid}/restore', json={'ver': 2, 'base_ver': 3}).json()['ver'] == 4
    assert carol.get(f'/api/sections/{sid}/file').content == v1
    assert carol.get(f'/api/sections/{sid}').json()['file']['name'] == '財報.docx'

    files = list((config.DATA_DIR / 'attachments').iterdir())
    assert len(files) == 2                                                    # 同一份檔案只存一次
    cx = raw()
    logs = [json.loads(d) for (d,) in cx.execute("select detail from audit_log where action='section_upload' order by id")]
    assert [x['file'] for x in logs] == ['財報.docx', '財報-修正.docx']

    # 匯出：上傳的 Word 原樣嵌入
    carol.delete(f'/api/sections/{sid}/lock')
    out = alice.get(f'/api/reports/{rep["id"]}/export.docx')
    assert out.status_code == 200
    z = zipfile.ZipFile(io.BytesIO(out.content))
    assert z.read('word/upload1.docx') == v1
    assert b'w:altChunk' in z.read('word/document.xml')
    assert 'upload1.docx' in z.read('word/_rels/document.xml.rels').decode()
    assert 'upload1.docx' in z.read('[Content_Types].xml').decode()
    etree.fromstring(z.read('word/document.xml'))                              # 本文仍是合法 XML
    assert z.testzip() is None


def test_upload_checks(world, rep):
    alice, carol, bob, admin = world['alice'], world['carol'], world['bob'], world['admin']
    sid = _upsec(rep)
    alice.put(f'/api/sections/{sid}/assign', json={'writer': 'carol'})
    ok = make_docx('財報')
    assert _up(carol, sid, ok, 1, '財報.doc').status_code == 400               # 副檔名
    r = _up(carol, sid, b'not a zip', 1)
    assert r.status_code == 400 and r.json()['error'] == 'bad_file'
    assert _up(bob, sid, ok, 1).status_code == 404                             # 別人的報告
    assert _up(admin, sid, ok, 1).status_code == 403                           # admin 不碰內容
    rich = rep['chapters'][0]['sections'][0]['id']
    alice.put(f'/api/sections/{rich}/assign', json={'writer': 'carol'})
    assert _up(carol, rich, ok, 1).json()['error'] == 'not_upload_section'
    # 別人持有編輯鎖
    assert alice.post(f'/api/sections/{sid}/lock').status_code == 200
    assert _up(carol, sid, ok, 1).status_code == 423
    alice.delete(f'/api/sections/{sid}/lock')
    assert _up(carol, sid, ok, 1).status_code == 200
    assert bob.get(f'/api/sections/{sid}/file').status_code == 404
    assert admin.get(f'/api/sections/{sid}/file').status_code == 403
    # 送審中不能上傳
    assert carol.post(f'/api/sections/{sid}/submit', json={}).status_code == 200
    assert _up(carol, sid, make_docx('再改'), 2).status_code == 403


def test_upload_size_limit(world, rep, monkeypatch):
    monkeypatch.setattr(config, 'MAX_UPLOAD_MB', 0)
    sid = _upsec(rep)
    r = _up(world['alice'], sid, make_docx('財報'), 1)
    assert r.status_code == 400 and r.json()['error'] == 'too_large'
