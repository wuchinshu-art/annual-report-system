"""測試資料腳本：在空的資料庫建出兩本測試報告；重跑不重複建立。"""
from scripts import seed_test_data


def test_seed_creates_and_is_idempotent(login, raw):
    ids = seed_test_data.main([])
    assert len(ids) == 2
    cx = raw()
    reps = cx.execute('select id, report_type, year, title, owner from report order by id').fetchall()
    assert [(r[1], r[2], r[4]) for r in reps] == [('internal', 2026, 'testpm'), ('agm_test', 2027, 'testpm')]
    for rid, n_upload in ((ids[0], 1), (ids[1], 1)):
        secs = cx.execute('''select s.writer, s.current_ver, s.kind from section s join chapter c on c.id=s.chapter_id
                             where c.report_id=?''', (rid,)).fetchall()
        assert all(w for w, _, _ in secs)                                   # 每節都有撰稿人
        assert sum(k == 'upload' for _, _, k in secs) == n_upload
        assert all(v == 2 for _, v, k in secs if k != 'upload')             # 非上傳節都已填
    # 撰稿人只看得到自己的節，內容是測試資料
    hr = login('test.hr')
    rep = hr.get(f'/api/reports/{ids[0]}').json()
    mine = [s for c in rep['chapters'] for s in c['sections'] if s['can']['read']]
    assert [s['code'] for s in mine] == ['6.1', '6.2', '6.3']
    body = str(hr.get(f"/api/sections/{mine[0]['id']}").json()['content'])
    assert '測試資料' in body and '【請填寫】' not in body
    # 重跑：沿用，不新增報告與版本
    n_ver = cx.execute('select count(*) from section_version').fetchone()[0]
    assert seed_test_data.main([]) == ids
    assert cx.execute('select count(*) from report').fetchone()[0] == 2
    assert cx.execute('select count(*) from section_version').fetchone()[0] == n_ver


def test_seed_skips_password_writers(login, raw):
    admin = login('admin')
    assert admin.post('/api/users', json={'account': 'test.hr', 'name': '人資', 'dept_code': '人資部', 'password': 'Start1234'}).status_code == 201
    ids = seed_test_data.main(['--only', 'internal'])
    cx = raw()
    assert cx.execute("select failed_logins from app_user where account='test.hr'").fetchone()[0] == 0
    savers = {a for (a,) in cx.execute("select actor from audit_log where action='section_save'")}
    assert 'test.hr' not in savers and 'testpm' in savers
    assert cx.execute('''select count(*) from section s join chapter c on c.id=s.chapter_id
                         where c.report_id=? and s.writer='test.hr' and s.current_ver=2''', (ids[0],)).fetchone()[0] == 3


def test_seed_reviewers_and_approvals(login, raw):
    ids = seed_test_data.main(['--only', 'agm', '--approvals'])
    cx = raw()
    secs = dict(cx.execute('''select s.code, s.status || '/' || s.writer || '/' || s.reviewer from section s
                              join chapter c on c.id=s.chapter_id where c.report_id=?''', (ids[0],)).fetchall())
    assert all(v.split('/')[1] != v.split('/')[2] for v in secs.values())   # 審稿人不是撰稿人
    assert secs['1.1'].startswith('approved') and secs['4.4'].startswith('approved')
    assert secs['5.1'].startswith('submitted') and secs['2.1'].startswith('submitted') and secs['4.6'].startswith('submitted')
    assert [t['code'] for t in login('testpm').get('/api/inbox').json()['todo']] == ['5.1', '2.1']
    assert [t['code'] for t in login('test.governance').get('/api/inbox').json()['todo']] == ['4.6']
    assert cx.execute('select count(*) from proxy').fetchone()[0] == 0
    # 重跑不重複送審
    n = cx.execute('select count(*) from approval').fetchone()[0]
    seed_test_data.main(['--only', 'agm', '--approvals'])
    assert cx.execute('select count(*) from approval').fetchone()[0] == n == 6
