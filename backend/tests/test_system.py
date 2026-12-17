import io, sqlite3
import pytest
from docx import Document
from app.template_import import parse, summary
from conftest import DOCX, XLSX


def first_section(rep):
    return rep['chapters'][0]['sections'][0]


def test_template_parse():
    ch = parse(DOCX, XLSX)
    assert summary(ch) == {'chapters': 7, 'sections': 37, 'tables': 55}
    assert ch[1]['sections'][0]['code'] == '2.1' and ch[1]['sections'][0]['dept'].startswith('股務')
    assert ch[-1]['sections'][0]['kind'] == 'upload'
    tbl = next(n for n in ch[1]['sections'][0]['content']['content'] if n['type'] == 'table')
    assert tbl['content'][0]['content'][0]['attrs'] == {'colspan': 1, 'rowspan': 2}   # 直向合併
    assert tbl['content'][0]['content'][7]['attrs'] == {'colspan': 2, 'rowspan': 1}   # 橫向合併


def test_template_import_and_view(world):
    t = world['alice'].get(f"/api/templates/{world['tid']}").json()
    assert t['counts'] == {'chapters': 7, 'sections': 37, 'tables': 55} and t['chapters'][1]['sections'][0]['code'] == '2.1'
    assert world['alice'].post('/api/templates/import', data={'name': 'x'}, files={'docx': ('a.docx', b'x')}).status_code == 403


def test_login_and_roles(login, world):
    assert world['admin'].get('/api/me').json()['roles'] == ['admin']
    assert world['alice'].get('/api/me').json()['roles'] == ['pm']
    assert world['carol'].get('/api/users').json()[0].keys() == {'account', 'name', 'dept_code'}
    assert world['carol'].put('/api/users/carol', json={'roles': ['admin']}).status_code == 403
    assert world['admin'].put('/api/users/admin', json={'roles': []}).status_code == 409
    assert world['admin'].put('/api/users/x', json={'roles': ['boss']}).status_code == 400
    assert login('admin').get('/api/audit').status_code == 200
    from fastapi.testclient import TestClient
    from app.main import app
    assert TestClient(app).get('/api/me').status_code == 401


def test_pm_sees_only_own_reports(world, rep):
    alice, bob, admin, carol = world['alice'], world['bob'], world['admin'], world['carol']
    assert rep['owner'] == 'alice' and rep['title'] == '2027 年股東會年報'
    assert len(rep['chapters']) == 7 and sum(len(c['sections']) for c in rep['chapters']) == 37
    assert rep['can']['manage'] and rep['can']['export']
    assert bob.get('/api/reports').json() == []
    assert bob.get(f"/api/reports/{rep['id']}").status_code == 404
    assert bob.patch(f"/api/reports/{rep['id']}", json={'title': 'x'}).status_code == 404
    assert carol.post('/api/reports', json={'template_id': world['tid'], 'year': 2028}).status_code == 403
    assert bob.post('/api/reports', json={'template_id': world['tid'], 'year': 2028, 'owner': 'alice'}).status_code == 403
    # admin 看得到全部報告與結構，但預設不看內容、不匯出
    assert [r['id'] for r in admin.get('/api/reports').json()] == [rep['id']]
    sid = first_section(rep)['id']
    assert admin.get(f'/api/sections/{sid}').status_code == 403
    assert admin.get(f"/api/reports/{rep['id']}/export.docx").status_code == 403
    assert alice.get(f'/api/sections/{sid}').json()['content']['type'] == 'doc'


def test_duplicate_year(world, rep):
    r = world['bob'].post('/api/reports', json={'template_id': world['tid'], 'year': 2027})
    assert r.status_code == 409 and r.json()['error'] == 'duplicate'


def test_assign_and_writer(world, rep):
    alice, carol = world['alice'], world['carol']
    s1, s2 = rep['chapters'][1]['sections'][:2]
    assert alice.put(f"/api/sections/{s1['id']}/assign", json={'writer': 'nobody'}).status_code == 400
    assert alice.put(f"/api/sections/{s1['id']}/assign", json={'writer': 'carol', 'due_date': '2027-03-15'}).status_code == 200
    assert [r['id'] for r in carol.get('/api/reports').json()] == [rep['id']]
    tree = carol.get(f"/api/reports/{rep['id']}").json()
    assert not tree['can']['manage']
    assert carol.get(f"/api/sections/{s1['id']}").status_code == 200
    assert carol.get(f"/api/sections/{s2['id']}").status_code == 403
    assert carol.put(f"/api/sections/{s1['id']}/assign", json={'writer': 'bob'}).status_code == 403
    assert carol.put(f"/api/sections/{s2['id']}/content", json={'base_ver': 1, 'content': {'type': 'doc', 'content': []}}).status_code == 403


def test_versions(world, rep):
    alice, sid = world['alice'], first_section(rep)['id']
    doc = {'type': 'doc', 'content': [{'type': 'paragraph', 'content': [{'type': 'text', 'text': '本年度營業結果…'}]}]}
    assert alice.put(f'/api/sections/{sid}/content', json={'base_ver': 1, 'content': doc}).json() == {'ver': 2, 'changed': True}
    assert alice.put(f'/api/sections/{sid}/content', json={'base_ver': 2, 'content': doc}).json() == {'ver': 2, 'changed': False}
    r = alice.put(f'/api/sections/{sid}/content', json={'base_ver': 1, 'content': doc})
    assert r.status_code == 409 and r.json()['error'] == 'version_conflict'
    assert [v['milestone'] for v in alice.get(f'/api/sections/{sid}/versions').json()] == ['manual', 'template']
    assert alice.get(f'/api/sections/{sid}').json()['content'] == doc


def test_admin_reassign_and_delete(world, rep):
    admin, alice, bob = world['admin'], world['alice'], world['bob']
    assert alice.patch(f"/api/reports/{rep['id']}", json={'owner': 'bob'}).status_code == 403
    assert admin.patch(f"/api/reports/{rep['id']}", json={'owner': 'nobody'}).status_code == 400  # 帳號不存在
    assert admin.patch(f"/api/reports/{rep['id']}", json={'owner': 'bob'}).json()['owner'] == 'bob'
    assert alice.get(f"/api/reports/{rep['id']}").status_code == 404
    assert bob.get(f"/api/reports/{rep['id']}").status_code == 200
    assert alice.delete(f"/api/reports/{rep['id']}").status_code == 404
    assert admin.delete(f"/api/reports/{rep['id']}").status_code == 200
    assert admin.get('/api/reports').json() == []


def test_append_only_triggers(rep, raw):
    cx = raw()
    for sql in ('update section_version set hash=1', 'delete from section_version',
                'update audit_log set actor=1', 'delete from audit_log'):
        with pytest.raises(sqlite3.IntegrityError):
            cx.execute(sql)


def test_export_docx(world, rep):
    r = world['alice'].get(f"/api/reports/{rep['id']}/export.docx")
    assert r.status_code == 200
    d = Document(io.BytesIO(r.content))
    styles = [p.style.name for p in d.paragraphs]
    assert styles.count('Heading 1') == 7 and styles.count('Heading 2') == 37
    assert len(d.tables) == 56  # 55 個表格骨架＋封裏表
    assert '草稿' in d.sections[0].header.paragraphs[-1].text
    assert any(a['action'] == 'report_export' for a in world['admin'].get('/api/audit').json())
