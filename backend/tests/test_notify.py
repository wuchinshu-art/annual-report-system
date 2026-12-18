"""郵件通知：指派、送審、每一關往下呈、退回、核可、加簽、抽回、整本核定；代理人副本；背景寄送與重試。"""
from datetime import date, timedelta
import pytest
from app import config, notify


class FakeSMTP:
    sent, fail_to, down = [], set(), False

    def __init__(self, host, port, timeout=None):
        if FakeSMTP.down:
            raise OSError('connection refused')
        self.host, self.port = host, port

    def starttls(self):
        pass

    def send_message(self, msg):
        if msg['To'] in FakeSMTP.fail_to:
            raise OSError('mailbox unavailable')
        FakeSMTP.sent.append(msg)

    def quit(self):
        pass


@pytest.fixture
def smtp(monkeypatch):
    FakeSMTP.sent, FakeSMTP.fail_to, FakeSMTP.down = [], set(), False
    monkeypatch.setattr(config, 'SMTP_HOST', 'notes-smtp.etron.com.tw')
    monkeypatch.setattr(config, 'APP_URL', 'https://ar.example')
    monkeypatch.setattr(notify.smtplib, 'SMTP', FakeSMTP)
    return FakeSMTP


@pytest.fixture
def people(world):
    admin = world['admin']
    for a in ('dave', 'boss'):
        admin.post('/api/users', json={'account': a, 'roles': []})
    for a in ('alice', 'carol', 'dave', 'boss'):
        assert admin.put(f'/api/users/{a}', json={'email': f'{a}@etron.com.tw', 'name': a.title()}).status_code == 200
    admin.put('/api/users/alice', json={'manager': 'boss'})
    return world


def outbox(raw, event=None):
    cx = raw()
    q = 'select event, account, to_addr, subject, body, sent_at, attempts, last_error from mail_outbox' + (' where event=?' if event else '') + ' order by id'
    cx.row_factory = __import__('sqlite3').Row
    return [dict(r) for r in cx.execute(q, (event,) if event else ())]


def _sec(rep):
    return rep['chapters'][0]['sections'][0]


def test_section_flow_mails(people, rep, login, raw, smtp):
    alice, carol = people['alice'], people['carol']
    s = _sec(rep)
    sid = s['id']
    assert alice.put(f'/api/sections/{sid}/assign', json={'writer': 'carol', 'reviewer': 'dave', 'due_date': '2027-01-15'}).status_code == 200
    m = outbox(raw, 'assign')
    assert [(x['account'], x['to_addr']) for x in m] == [('carol', 'carol@etron.com.tw'), ('dave', 'dave@etron.com.tw')]
    assert '撰稿人' in m[0]['subject'] and s['title'] in m[0]['subject'] and m[0]['subject'].startswith('【年報系統】')
    assert f'https://ar.example/sections/{sid}' in m[0]['body'] and '2027-01-15' in m[0]['body']
    alice.put(f'/api/sections/{sid}/assign', json={'writer': 'carol', 'due_date': '2027-01-20'})   # 沒換人：不再通知
    assert len(outbox(raw, 'assign')) == 2
    alice.put(f'/api/sections/{sid}/assign', json={'reviewer': 'alice'})                             # 指派自己：不寄給自己
    assert len(outbox(raw, 'assign')) == 2
    alice.put(f'/api/sections/{sid}/assign', json={'reviewer': 'dave'})

    # 送審 → 審稿人；審稿人核可 → 專案經理；專案經理核可 → 撰稿人
    assert carol.post(f'/api/sections/{sid}/submit', json={'comment': '請審'}).status_code == 200
    m = outbox(raw, 'submit')
    assert [x['account'] for x in m] == ['dave'] and '請審' in m[0]['body'] and f'/sections/{sid}' in m[0]['body']
    dave = login('dave')
    assert dave.post(f'/api/sections/{sid}/approve', json={'comment': '可'}).status_code == 200
    assert [x['account'] for x in outbox(raw, 'next')] == ['alice']
    assert alice.post(f'/api/sections/{sid}/approve', json={}).status_code == 200
    assert [x['account'] for x in outbox(raw, 'approved')] == ['carol']

    # 重新開放 → 再送 → 退回：通知送審人
    alice.post(f'/api/sections/{sid}/reopen', json={})
    carol.post(f'/api/sections/{sid}/submit', json={})
    dave.post(f'/api/sections/{sid}/return', json={'comment': '數字有誤'})
    r = outbox(raw, 'returned')
    assert [x['account'] for x in r] == ['carol'] and '數字有誤' in r[0]['body']

    # 加簽與抽回
    carol.post(f'/api/sections/{sid}/submit', json={})
    dave.post(f'/api/sections/{sid}/extra', json={'account': 'boss', 'comment': '請法務看'})
    assert [x['account'] for x in outbox(raw, 'extra')] == ['boss']
    carol.post(f'/api/sections/{sid}/withdraw', json={})
    assert [x['account'] for x in outbox(raw, 'withdrawn')] == ['boss']

    # 背景寄送
    assert notify.send_pending() == (len(outbox(raw)), 0)
    msg = smtp.sent[0]
    assert msg['From'] == '年報編製系統 <annual-report@etron.com.tw>' and msg['To'] == 'carol@etron.com.tw'
    assert 'https://ar.example/sections/' in msg.get_content()
    assert all(x['sent_at'] for x in outbox(raw))
    assert notify.send_pending() == (0, 0)


def test_proxy_copy_and_missing_email(people, rep, login, raw, smtp):
    alice, admin = people['alice'], people['admin']
    admin.post('/api/users', json={'account': 'vice', 'roles': []})              # 沒有 email
    admin.post('/api/users', json={'account': 'vice2', 'roles': [], 'email': 'vice2@etron.com.tw'})
    today = date.today()
    dave = login('dave')
    for p in ('vice', 'vice2'):
        assert dave.post('/api/proxies', json={'proxy_account': p, 'start_date': today.isoformat(),
                                               'end_date': (today + timedelta(days=2)).isoformat()}).status_code == 201
    sid = _sec(rep)['id']
    alice.put(f'/api/sections/{sid}/assign', json={'writer': 'carol', 'reviewer': 'dave'})
    people['carol'].post(f'/api/sections/{sid}/submit', json={})
    m = outbox(raw, 'submit')
    assert [x['account'] for x in m] == ['dave', 'vice', 'vice2']
    assert '代理人' in m[2]['body'] and '代理人' not in m[0]['body']
    assert m[1]['to_addr'] == '' and m[1]['last_error'] and m[1]['attempts'] >= config.MAIL_MAX_ATTEMPTS   # 沒有 email：不嘗試寄
    assert notify.send_pending() == (4, 0)                                       # 指派 2 封＋送審 dave、vice2

    # admin 看得到寄送狀況；補上 email 後重寄
    ob = admin.get('/api/mail-outbox?status=failed').json()
    assert ob['enabled'] and ob['stats']['failed'] == 1 and ob['mails'][0]['account'] == 'vice'
    mid = ob['mails'][0]['id']
    assert admin.post(f'/api/mail-outbox/{mid}/retry').json()['error'] == 'no_email'
    admin.put('/api/users/vice', json={'email': 'vice@etron.com.tw'})
    assert admin.post(f'/api/mail-outbox/{mid}/retry').status_code == 200
    assert notify.send_pending() == (1, 0) and smtp.sent[-1]['To'] == 'vice@etron.com.tw'
    assert alice.get('/api/mail-outbox').status_code == 403


def test_send_failures_retry(people, rep, raw, smtp, monkeypatch):
    monkeypatch.setattr(config, 'MAIL_MAX_ATTEMPTS', 2)
    sid = _sec(rep)['id']
    people['alice'].put(f'/api/sections/{sid}/assign', json={'writer': 'carol', 'reviewer': 'dave'})
    smtp.down = True
    assert notify.send_pending() == (0, 2)
    assert all(x['attempts'] == 1 and '連不上' in x['last_error'] for x in outbox(raw))
    smtp.down, smtp.fail_to = False, {'dave@etron.com.tw'}
    assert notify.send_pending() == (1, 1)
    assert notify.send_pending() == (0, 0)                                       # dave 已達重試上限
    assert people['admin'].get('/api/mail-outbox').json()['stats'] == {'sent': 1, 'pending': 0, 'failed': 1}


def test_no_smtp_only_queues(people, rep, raw, monkeypatch):
    monkeypatch.setattr(config, 'SMTP_HOST', '')
    sid = _sec(rep)['id']
    people['alice'].put(f'/api/sections/{sid}/assign', json={'writer': 'carol'})
    assert notify.send_pending() == (0, 0)
    m = outbox(raw)
    assert len(m) == 1 and m[0]['sent_at'] is None
    assert 'http://testserver/sections/' in m[0]['body']                         # 沒設 APP_URL：用連線的網址


def test_edition_mails(people, rep, login, raw, smtp):
    alice = people['alice']
    cx = raw()
    cx.execute("update section set status='approved', approved_ver=current_ver")
    cx.commit()
    rid = rep['id']
    ed = alice.post(f'/api/reports/{rid}/submit', json={'comment': '請核定'}).json()['editions'][0]
    m = outbox(raw, 'edition_submit')
    assert [x['account'] for x in m] == ['boss'] and f'https://ar.example/reports/{rid}' in m[0]['body'] and '請核定' in m[0]['body']
    boss = login('boss')
    boss.post(f'/api/editions/{ed["id"]}/extra', json={'account': 'dave'})
    assert [x['account'] for x in outbox(raw, 'edition_extra')] == ['dave']
    login('dave').post(f'/api/editions/{ed["id"]}/approve', json={})
    assert [x['account'] for x in outbox(raw, 'edition_next')] == ['boss']
    boss.post(f'/api/editions/{ed["id"]}/return', json={'comment': '第三章再修'})
    r = outbox(raw, 'edition_returned')
    assert [x['account'] for x in r] == ['alice'] and '第三章再修' in r[0]['body']
    ed = alice.post(f'/api/reports/{rid}/submit', json={}).json()['editions'][0]
    alice.post(f'/api/reports/{rid}/withdraw', json={})
    assert [x['account'] for x in outbox(raw, 'edition_withdrawn')] == ['boss']
    ed = alice.post(f'/api/reports/{rid}/submit', json={}).json()['editions'][0]
    boss.post(f'/api/editions/{ed["id"]}/approve', json={})
    f = outbox(raw, 'edition_frozen')
    assert [x['account'] for x in f] == ['alice'] and 'v3' in f[0]['subject']
