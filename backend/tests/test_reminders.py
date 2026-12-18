"""截止日提醒：截止前 3 天起每天、逾期後每天；每人每天一封彙整信。"""
from datetime import date, timedelta
import sqlite3
import pytest
from app import config, reminders

DAY = date(2027, 3, 10)


@pytest.fixture
def setup(world, rep, raw, monkeypatch):
    monkeypatch.setattr(config, 'APP_URL', 'https://ar.example')
    admin, alice = world['admin'], world['alice']
    for a in ('dave', 'vice'):
        admin.post('/api/users', json={'account': a, 'roles': []})
    sids = [s['id'] for c in rep['chapters'] for s in c['sections']]
    due = {0: DAY + timedelta(days=3), 1: DAY + timedelta(days=4), 2: DAY - timedelta(days=2), 3: DAY, 4: DAY - timedelta(days=1)}
    for i, d in due.items():
        alice.put(f'/api/sections/{sids[i]}/assign', json={'writer': 'carol', 'reviewer': 'dave', 'due_date': d.isoformat()})
    alice.put(f'/api/sections/{sids[3]}/assign', json={'writer': None})                   # 沒有撰稿人：提醒專案經理
    cx = raw()
    cx.execute("update section set writer=null where id=?", (sids[3],))
    cx.commit()
    assert world['carol'].post(f'/api/sections/{sids[4]}/submit', json={}).status_code == 200   # 送審中：提醒審稿人
    return {'sids': sids}


def mails(raw):
    cx = raw()
    cx.row_factory = sqlite3.Row
    return {r['account']: dict(r) for r in cx.execute("select account, subject, body from mail_outbox where event='reminder'")}


def test_reminders(world, setup, raw):
    sids = setup['sids']
    sent = reminders.run(DAY)
    assert sorted(sent) == ['alice', 'carol', 'dave']
    m = mails(raw)
    carol = m['carol']
    # carol：第 0 節還有 3 天、第 2 節逾期 2 天；第 1 節還有 4 天不提醒；第 4 節已送審不提醒她
    assert '1 節已逾期' in carol['subject'] and '1 節即將到期' in carol['subject']
    assert '已逾期 2 天' in carol['body'] and '還有 3 天' in carol['body'] and '還有 4 天' not in carol['body']
    assert f'https://ar.example/sections/{sids[0]}' in carol['body'] and f'/sections/{sids[1]}' not in carol['body']
    assert f'/sections/{sids[4]}' not in carol['body']
    # dave：送審中、逾期 1 天的節輪到他簽
    assert '待你簽核' in m['dave']['body'] and '已逾期 1 天' in m['dave']['body']
    # alice（專案經理）：沒有撰稿人、今天到期的節＋自己報告裡逾期的節
    a = m['alice']['body']
    assert '今天到期' in a and f'/sections/{sids[3]}' in a
    assert f'/sections/{sids[2]}' in a and '目前在' in a and f'/sections/{sids[4]}' in a
    # 同一天不重寄；隔天再寄（逾期每天提醒）
    assert reminders.run(DAY) == []
    assert sorted(reminders.run(DAY + timedelta(days=1))) == ['alice', 'carol', 'dave']
    assert len(raw().execute("select 1 from mail_outbox where event='reminder'").fetchall()) == 6


def test_reminders_stop_when_done(world, setup, raw, login):
    sids = setup['sids']
    carol = world['carol']
    for i in (0, 2):
        assert carol.post(f'/api/sections/{sids[i]}/submit', json={}).status_code == 200
    dave = login('dave')
    for i in (0, 2, 4):
        dave.post(f'/api/sections/{sids[i]}/approve', json={})
        world['alice'].post(f'/api/sections/{sids[i]}/approve', json={})
    sent = reminders.run(DAY)
    assert 'carol' not in sent and 'dave' not in sent                                       # 都核可了
    assert sent == ['alice']                                                                # 只剩沒撰稿人的那一節


def test_reminders_proxy_and_report_status(world, setup, raw, login):
    today = date.today()
    assert login('dave').post('/api/proxies', json={'proxy_account': 'vice', 'start_date': today.isoformat(),
                                                    'end_date': (today + timedelta(days=1)).isoformat()}).status_code == 201
    assert 'vice' in reminders.run(DAY)
    assert '你代理 dave' in mails(raw)['vice']['body']
    # 核定中、已定版的報告不提醒
    cx = raw()
    cx.execute("update report set status='frozen'")
    cx.commit()
    assert reminders.run(DAY + timedelta(days=1)) == []


def test_maybe_run_hour(world, setup, monkeypatch):
    calls = []
    monkeypatch.setattr(reminders, 'run', lambda d: calls.append(d))
    monkeypatch.setattr(reminders, '_last_day', None)
    monkeypatch.setattr(config, 'REMINDER_HOUR', 25)                                        # 還沒到時間
    reminders.maybe_run()
    assert calls == []
    monkeypatch.setattr(config, 'REMINDER_HOUR', 0)
    reminders.maybe_run()
    reminders.maybe_run()                                                                   # 同一天只跑一次
    assert len(calls) == 1
