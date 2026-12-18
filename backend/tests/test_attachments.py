"""內文圖片與參考附件。"""
import io, json, struct, zipfile, zlib
from app import config
from app.diff import blocks


def png(w=4, h=3, color=(255, 0, 0)):
    raw = b''.join(b'\x00' + bytes(color) * w for _ in range(h))
    chunk = lambda t, d: struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d))
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0)) + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b'')


def IMG(src, alt='圖.png'):
    return {'type': 'image', 'attrs': {'src': src, 'alt': alt, 'title': None}}


def D(*c):
    return {'type': 'doc', 'content': list(c)}


def P(t):
    return {'type': 'paragraph', 'content': [{'type': 'text', 'text': t}]}


def _setup(world, rep, i=0):
    sid = [s['id'] for c in rep['chapters'] for s in c['sections'] if s['kind'] == 'rich'][i]
    world['admin'].post('/api/users', json={'account': 'dave', 'roles': []})       # 已存在時回 409，不影響
    r = world['alice'].put(f'/api/sections/{sid}/assign', json={'writer': 'carol', 'reviewer': 'dave'})
    assert r.status_code == 200, r.text
    return sid


def _img(c, sid, data, name='組織圖.png'):
    return c.post(f'/api/sections/{sid}/images', files={'file': (name, data, 'image/png')})


def test_image_upload_and_export(world, rep, raw):
    alice, carol = world['alice'], world['carol']
    sid = _setup(world, rep)
    r = _img(carol, sid, png(800, 600))
    assert r.status_code == 200, r.text
    img = r.json()
    assert img['src'].startswith(f'/api/sections/{sid}/images/') and (img['width'], img['height']) == (800, 600)
    g = carol.get(img['src'])
    assert g.status_code == 200 and g.headers['content-type'] == 'image/png' and g.headers['x-content-type-options'] == 'nosniff'
    assert _img(carol, sid, png(800, 600)).json()['src'] == img['src']           # 同一張圖不重複登記

    cur = carol.get(f'/api/sections/{sid}').json()
    doc = D(P('組織圖如下'), IMG(img['src'], '組織圖.png'),
            IMG('/api/sections/999/images/' + 'a' * 64, '別節的圖'))               # 不是這份報告的圖：匯出時略過
    assert carol.put(f'/api/sections/{sid}/content', json={'base_ver': cur['current_ver'], 'content': doc}).status_code == 200
    assert carol.get(f'/api/sections/{sid}').json()['content'] == doc
    carol.delete(f'/api/sections/{sid}/lock')

    out = alice.get(f'/api/reports/{rep["id"]}/export.docx')
    z = zipfile.ZipFile(io.BytesIO(out.content))
    media = [n for n in z.namelist() if n.startswith('word/media/')]
    assert any(z.read(n) == png(800, 600) for n in media)
    xml = z.read('word/document.xml').decode()
    assert '［圖片無法匯出］' in xml
    # 寬度不超過版面
    from docx import Document
    d = Document(io.BytesIO(out.content))
    sec = d.sections[-1]
    assert all(s.width <= sec.page_width - sec.left_margin - sec.right_margin for s in d.inline_shapes)

    cx = raw()
    assert cx.execute("select count(*) from audit_log where action='section_image'").fetchone()[0] == 1


def test_image_checks(world, rep):
    alice, carol, bob, admin = world['alice'], world['carol'], world['bob'], world['admin']
    sid = _setup(world, rep)
    assert _img(carol, sid, b'<svg xmlns="http://www.w3.org/2000/svg"/>', 'x.svg').json()['error'] == 'bad_image'
    assert _img(carol, sid, b'not an image').status_code == 400
    assert _img(bob, sid, png()).status_code == 404
    assert _img(admin, sid, png()).status_code == 403
    src = _img(carol, sid, png()).json()['src']
    assert bob.get(src).status_code == 404
    assert admin.get(src).status_code == 403
    # 別節的路徑拿不到這張圖（即使知道雜湊）
    other = _setup(world, rep, 1)
    assert carol.get(src.replace(f'/sections/{sid}/', f'/sections/{other}/')).status_code == 404
    # 上傳 Word 的節不能插圖
    up = next(s['id'] for c in rep['chapters'] for s in c['sections'] if s['kind'] == 'upload')
    assert _img(alice, up, png()).json()['error'] == 'upload_section'
    # 大小上限
    config_mb = config.MAX_IMAGE_MB
    try:
        config.MAX_IMAGE_MB = 0
        assert _img(carol, sid, png()).json()['error'] == 'too_large'
    finally:
        config.MAX_IMAGE_MB = config_mb


def test_image_diff():
    a = D(P('文字'), IMG('/api/sections/1/images/' + 'a' * 64, '組織圖.png'))
    b = D(P('文字'), IMG('/api/sections/1/images/' + 'b' * 64, '組織圖.png'))
    assert blocks(a)[1] == ('img', '圖片：組織圖.png（aaaaaaaa）')
    assert blocks(a) != blocks(b)                                                    # 同名不同圖也看得出來


def _att(c, sid, data=b'%PDF-1.4 test', name='佐證.pdf'):
    return c.post(f'/api/sections/{sid}/attachments', files={'file': (name, data, 'application/pdf')})


def test_attachments(world, rep, login, raw):
    alice, carol, bob, admin = world['alice'], world['carol'], world['bob'], world['admin']
    sid = _setup(world, rep)
    dave = login('dave')
    r = _att(carol, sid)
    assert r.status_code == 201, r.text
    fid = r.json()['id']
    assert _att(dave, sid, b'a,b\n1,2', '數據.csv').status_code == 201              # 審稿人也可以附
    assert _att(alice, sid, b'x', '說明.txt').status_code == 201
    ls = carol.get(f'/api/sections/{sid}/attachments').json()
    assert [(f['name'], f['created_by'], f['can_remove']) for f in ls] == [('佐證.pdf', 'carol', True), ('數據.csv', 'dave', False), ('說明.txt', 'alice', False)]
    assert [f['can_remove'] for f in alice.get(f'/api/sections/{sid}/attachments').json()] == [True, True, True]
    g = carol.get(f'/api/sections/{sid}/attachments/{fid}')
    assert g.content == b'%PDF-1.4 test' and g.headers['content-type'] == 'application/octet-stream'
    assert 'attachment;' in g.headers['content-disposition']
    assert carol.get(f'/api/sections/{sid}').json()['can']['attach']

    # 檢查
    assert _att(carol, sid, b'MZ', 'run.exe').json()['error'] == 'bad_file'
    assert _att(carol, sid, b'<script>', 'x.html').status_code == 400
    assert _att(bob, sid).status_code == 404
    assert _att(admin, sid).status_code == 403
    assert admin.get(f'/api/sections/{sid}/attachments').status_code == 403
    other = _setup(world, rep, 1)
    assert carol.get(f'/api/sections/{other}/attachments/{fid}').status_code == 404  # 別節的編號

    # 移除：上傳者或專案經理；只是不再列出
    dave_file = ls[1]['id']
    assert carol.delete(f'/api/sections/{sid}/attachments/{dave_file}').status_code == 403
    assert alice.delete(f'/api/sections/{sid}/attachments/{dave_file}').status_code == 200
    assert carol.delete(f'/api/sections/{sid}/attachments/{fid}').status_code == 200
    assert carol.delete(f'/api/sections/{sid}/attachments/{fid}').status_code == 404
    assert [f['name'] for f in carol.get(f'/api/sections/{sid}/attachments').json()] == ['說明.txt']
    assert carol.get(f'/api/sections/{sid}/attachments/{fid}').status_code == 404
    cx = raw()
    acts = [a for (a,) in cx.execute("select action from audit_log where action like 'section_%tach' order by id")]
    assert acts == ['section_attach'] * 3 + ['section_detach'] * 2
    assert cx.execute('select count(*) from section_attachment where removed_at is not null').fetchone()[0] == 2

    # 送審中仍可附佐證資料
    assert carol.post(f'/api/sections/{sid}/submit', json={}).status_code == 200
    assert _att(carol, sid, b'%PDF-1.4 later', '補充.pdf').status_code == 201


def test_delete_report_with_attachments(world, rep):
    sid = _setup(world, rep)
    _att(world['carol'], sid)
    _img(world['carol'], sid, png())
    assert world['alice'].delete(f'/api/reports/{rep["id"]}').status_code == 200


def test_export_images_in_cells_and_lists(world, rep):
    alice, carol = world['alice'], world['carol']
    sid = _setup(world, rep)
    a = _img(carol, sid, png(300, 200, (0, 0, 255))).json()['src']
    b = _img(carol, sid, png(2000, 100, (0, 255, 0))).json()['src']
    cell = lambda *c: {'type': 'tableCell', 'content': list(c)}
    doc = D({'type': 'table', 'content': [{'type': 'tableRow', 'content': [
                cell(P('圖一'), IMG(a), {'type': 'bulletList', 'content': [{'type': 'listItem', 'content': [P('格內清單')]}]}),
                cell(IMG(b))]}]},
            {'type': 'bulletList', 'content': [{'type': 'listItem', 'content': [P('清單項目'), IMG(a)]}]})
    cur = carol.get(f'/api/sections/{sid}').json()
    assert carol.put(f'/api/sections/{sid}/content', json={'base_ver': cur['current_ver'], 'content': doc}).status_code == 200
    carol.delete(f'/api/sections/{sid}/lock')
    out = alice.get(f'/api/reports/{rep["id"]}/export.docx').content
    from docx import Document
    d = Document(io.BytesIO(out))
    sec = d.sections[-1]
    usable = sec.page_width - sec.left_margin - sec.right_margin
    shapes = d.inline_shapes
    assert len(shapes) == 3                                                    # 格內 2 張、清單裡 1 張
    assert all(shapes[i].width <= usable // 2 + 1 for i in (0, 1))            # 格內的圖不超過欄寬（兩欄各半）
    assert shapes[0].width < shapes[2].width <= usable                        # 清單裡的圖用版面寬度
    xml = zipfile.ZipFile(io.BytesIO(out)).read('word/document.xml').decode()
    assert any('• 格內清單' in c.text for t in d.tables for r in t.rows for c in r.cells)
    assert '清單項目' in xml and '［圖片無法匯出］' not in xml
