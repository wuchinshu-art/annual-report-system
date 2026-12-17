"""報告類型由 admin 維護。"""
import sqlite3
from app import config, db
from conftest import DOCX, XLSX


def _import(admin, rtype, name='t'):
    with DOCX.open('rb') as d, XLSX.open('rb') as x:
        return admin.post('/api/templates/import', data={'name': name, 'report_type': rtype},
                          files={'docx': ('t.docx', d), 'xlsx': ('t.xlsx', x)})


def test_seeded_types_and_permissions(world):
    admin, alice = world['admin'], world['alice']
    assert [t['code'] for t in alice.get('/api/report-types').json()] == ['agm', 'esg', 'internal']
    assert alice.post('/api/report-types', json={'code': 'board', 'name': '董事會報告'}).status_code == 403
    assert alice.put('/api/report-types/agm', json={'active': False}).status_code == 403
    assert alice.delete('/api/report-types/esg').status_code == 403
    for bad in ('1abc', 'a', 'bo-ard', '董事會'):
        assert admin.post('/api/report-types', json={'code': bad, 'name': 'x'}).status_code == 400, bad
    assert admin.post('/api/report-types', json={'code': 'agm', 'name': '另一個'}).status_code == 409
    assert admin.post('/api/report-types', json={'code': 'agm2', 'name': '股東會年報'}).status_code == 409


def test_new_type_used_for_templates_and_reports(world, raw):
    admin, alice = world['admin'], world['alice']
    r = admin.post('/api/report-types', json={'code': 'board_report', 'name': '董事會年度報告', 'description': '給董事會'})
    assert r.status_code == 201 and r.json()['seq'] == 4 and r.json()['templates'] == 0
    t = _import(admin, 'board_report', '董事會年度報告範本')
    assert t.status_code == 201 and t.json()['type_name'] == '董事會年度報告'
    rep = alice.post('/api/reports', json={'template_id': t.json()['id'], 'year': 2027})
    assert rep.status_code == 201 and rep.json()['title'] == '2027 年董事會年度報告'
    assert alice.post('/api/reports', json={'template_id': t.json()['id'], 'year': 2027}).status_code == 409
    # 改名：舊報告顯示新名稱
    assert admin.put('/api/report-types/board_report', json={'name': '董事會報告'}).status_code == 200
    assert alice.get(f'/api/reports/{rep.json()["id"]}').json()['type_name'] == '董事會報告'
    # 停用：不能再匯入或建立，但舊的照常顯示；一般使用者看不到停用的類型
    assert admin.put('/api/report-types/board_report', json={'active': False}).status_code == 200
    assert _import(admin, 'board_report').status_code == 400
    assert alice.post('/api/reports', json={'template_id': t.json()['id'], 'year': 2028}).status_code == 400
    assert 'board_report' not in [x['code'] for x in alice.get('/api/report-types').json()]
    assert [x for x in admin.get('/api/report-types').json() if x['code'] == 'board_report'][0]['reports'] == 1
    # 用到的不能刪，沒用到的可以
    assert admin.delete('/api/report-types/board_report').status_code == 409
    assert admin.post('/api/report-types', json={'code': 'tmp', 'name': '暫時'}).status_code == 201
    assert admin.delete('/api/report-types/tmp').status_code == 204
    assert _import(admin, 'nosuch').status_code == 400
    acts = [a for (a,) in raw().execute("select action from audit_log where action like 'report_type_%' order by id")]
    assert acts == ['report_type_create', 'report_type_update', 'report_type_update', 'report_type_create', 'report_type_delete']


def test_migration_keeps_existing_data(tmp_path, monkeypatch):
    """第 2 版資料庫（有範本與報告）升級後資料都在、外鍵仍然完整。"""
    path = tmp_path / 'old.db'
    cx = sqlite3.connect(path)
    cx.executescript(db.SCHEMA.read_text(encoding='utf-8'))
    cx.executescript(sorted(db.MIGRATIONS.glob('002_*.sql'))[0].read_text(encoding='utf-8'))
    cx.executescript('''pragma user_version=2;
        insert into app_user(account, name) values('pm1', 'PM');
        insert into template(report_type, name, structure, docx_path) values('esg', '永續', '[]', 'x.docx');
        insert into report(report_type, year, title, template_id, owner) values('esg', 2026, '2026 永續', 1, 'pm1');
        insert into chapter(report_id, seq, title) values(1, 1, '壹');''')
    cx.commit()
    cx.close()
    monkeypatch.setattr(config, 'DB_PATH', path)
    db.migrate()
    cx = sqlite3.connect(path)
    assert cx.execute('pragma user_version').fetchone()[0] >= 3
    backups = list((tmp_path / 'backups').glob('old-v2-*.db'))                # 升級前自動備份
    assert len(backups) == 1 and sqlite3.connect(backups[0]).execute('pragma user_version').fetchone()[0] == 2
    assert cx.execute('select report_type, name from template').fetchall() == [('esg', '永續')]
    assert cx.execute('select title, template_id from report').fetchall() == [('2026 永續', 1)]
    assert cx.execute('select count(*) from chapter where report_id=1').fetchone()[0] == 1
    assert cx.execute('pragma foreign_key_check').fetchall() == []
    cx.execute('pragma foreign_keys=on')
    try:
        cx.execute("insert into template(report_type, name, structure, docx_path) values('nosuch', 'x', '[]', 'x')")
        raise AssertionError('應該被外鍵擋下')
    except sqlite3.IntegrityError:
        pass
