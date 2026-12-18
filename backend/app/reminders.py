"""截止日提醒：每天早上（REMINDER_HOUR 點以後）寄一封彙整信給每個人。

- 截止前 REMINDER_DAYS_BEFORE 天（含）起每天提醒，逾期後每天提醒，直到這一節送審或核可。
- 撰稿中的節 → 撰稿人（沒指派撰稿人時給專案經理）；送審中的節 → 目前這一關的簽核人（＋今天的代理人）。
- 專案經理另外收到自己報告裡已逾期的節。
- 只看編製中或修訂中的報告；同一人同一天只寄一封（reminder_sent）。
"""
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from . import config
from .db import connect, row, rows, tx
from .flow import current_step
from .notify import link, proxies_of, queue

TZ = ZoneInfo('Asia/Taipei')


def today():
    return datetime.now(TZ).date()


def _when(due, day):
    d = (date.fromisoformat(due) - day).days
    return '今天到期' if d == 0 else f'還有 {d} 天' if d > 0 else f'已逾期 {-d} 天'


def collect(cx, day):
    """{帳號: [項目]}；項目 = (逾期?, 截止日, 文字, 連結路徑)。"""
    limit = (day + timedelta(days=config.REMINDER_DAYS_BEFORE)).isoformat()
    secs = rows(cx, '''select s.id, s.code, s.title, s.status, s.due_date, s.writer, r.owner, r.title report_title, w.name writer_name
                       from section s join chapter c on c.id=s.chapter_id join report r on r.id=c.report_id
                       left join app_user w on w.account=s.writer
                       where r.status in ('drafting','revising') and s.status in ('draft','submitted')
                         and s.due_date is not null and s.due_date<=? order by s.due_date''', limit)
    out = {}

    def add(acct, item):
        if acct and item not in out.setdefault(acct, []):
            out[acct].append(item)

    for s in secs:
        late = s['due_date'] < day.isoformat()
        name = f"{s['report_title']}／{(s['code'] or '').strip()} {s['title']}".replace('／ ', '／')
        when = f"截止 {s['due_date']}（{_when(s['due_date'], day)}）"
        path = f"/sections/{s['id']}"
        if s['status'] == 'draft':
            add(s['writer'] or s['owner'], (late, s['due_date'], f'{name}：{when}，待撰寫或送審', path))
            holder = s['writer_name'] or '（未指派撰稿人）'
        else:
            a = row(cx, "select id from approval where target_type='section' and target_id=? and status='pending'", s['id'])
            st = a and current_step(cx, a['id'])
            if not st:
                continue
            item = (late, s['due_date'], f'{name}：{when}，待你簽核', path)
            add(st['assignee'], item)
            for p in proxies_of(cx, st['assignee']):
                add(p, (late, s['due_date'], f'{name}：{when}，待簽核（你代理 {st["assignee"]}）', path))
            holder = (row(cx, 'select name from app_user where account=?', st['assignee']) or {'name': st['assignee']})['name']
        if late:
            add(s['owner'], (True, s['due_date'], f'{name}：{when}，目前在 {holder}', path))
    return out


def run(day=None):
    """寄出今天的提醒；回傳寄給了誰（帳號清單）。已寄過的人不重寄，可以重複呼叫。"""
    day = day or today()
    sent = []
    with tx() as cx:
        for acct, items in collect(cx, day).items():
            if row(cx, 'select 1 from reminder_sent where account=? and day=?', acct, day.isoformat()):
                continue
            late = sorted([i for i in items if i[0]], key=lambda i: i[1])
            soon = sorted([i for i in items if not i[0]], key=lambda i: i[1])
            lines = []
            if late:
                lines += [f'已逾期（{len(late)} 節）：'] + [f'・{i[2]}\n  {link(i[3])}' for i in late] + ['']
            if soon:
                lines += [f'即將到期（{len(soon)} 節）：'] + [f'・{i[2]}\n  {link(i[3])}' for i in soon] + ['']
            subject = '截止提醒：' + '、'.join(x for x in (late and f'{len(late)} 節已逾期', soon and f'{len(soon)} 節即將到期') if x)
            if queue(cx, 'reminder', [acct], subject, lines, '/inbox'):
                sent.append(acct)
            cx.execute('insert into reminder_sent(account, day, sections) values(?,?,?)', (acct, day.isoformat(), len(items)))
    return sent


_last_day = None


def maybe_run():
    """背景執行緒每次醒來呼叫：每天 REMINDER_HOUR 點以後跑一次。"""
    global _last_day
    now = datetime.now(TZ)
    if now.hour < config.REMINDER_HOUR or _last_day == now.date():
        return
    run(now.date())
    _last_day = now.date()
