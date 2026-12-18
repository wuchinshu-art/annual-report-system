"""郵件通知。

queue() 在動作的同一個交易裡把信寫進 mail_outbox（動作失敗就不會寄、寄信失敗也不影響動作），
背景執行緒 run_worker() 每 MAIL_INTERVAL 秒把還沒寄的信寄出，失敗的下次再試，最多 MAIL_MAX_ATTEMPTS 次。
收件人今天有代理人時，代理人也會收到一份（他可以代簽）。不寄給做這個動作的人自己。
"""
import logging, smtplib, threading
from contextvars import ContextVar
from datetime import date
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from . import config
from .db import connect, now, row, rows

log = logging.getLogger('annual-report.mail')
BASE_URL: ContextVar[str | None] = ContextVar('base_url', default=None)
SIGNATURE = '（年報編製系統自動通知，請勿直接回覆）'


def link(path):
    base = (config.APP_URL or BASE_URL.get() or '').rstrip('/')
    return base + path


def proxies_of(cx, acct):
    """今天代理 acct 的人。"""
    today = date.today().isoformat()
    return [x['proxy_account'] for x in rows(cx, 'select proxy_account from proxy where account=? and start_at<=? and end_at>?', acct, today, today)]


def queue(cx, event, accounts, subject, lines, path, actor=None, with_proxies=False):
    """排入通知信。accounts 可以有 None 或重複；actor（做這個動作的人）不寄。回傳排入的帳號。"""
    targets = []
    for a in accounts:
        if a and a not in targets:
            targets.append(a)
            if with_proxies:
                targets += [p for p in proxies_of(cx, a) if p not in targets]
    out = []
    url = link(path)
    for a in targets:
        if a == actor:
            continue
        u = row(cx, 'select name, email, active from app_user where account=?', a)
        if not u or not u['active']:
            continue
        proxy_note = [] if a in accounts else ['（你是代理人，收到這封信是因為被代理的同仁今天請假。）']
        body = '\n'.join([f"{u['name']} 您好：", '', *lines, *proxy_note, '', f'請點連結處理：{url}', '', SIGNATURE])
        email = (u['email'] or '').strip()
        cx.execute('insert into mail_outbox(event,account,to_addr,subject,body,attempts,last_error) values(?,?,?,?,?,?,?)',
                   (event, a, email, f'【年報系統】{subject}', body,
                    0 if email else config.MAIL_MAX_ATTEMPTS, None if email else '帳號沒有 email，無法寄送'))
        out.append(a)
    return out


def section_label(s, rep):
    return f"{rep['title']}／{(s.get('code') or '').strip()} {s['title']}".replace('／ ', '／')


def sender_addr():
    """MAIL_FROM；沒設定時用郵件伺服器的網域（notes-smtp.etron.com.tw → annual-report@etron.com.tw）。"""
    if config.MAIL_FROM:
        return config.MAIL_FROM
    host = config.SMTP_HOST.split('.')
    return 'annual-report@' + '.'.join(host[1:] if len(host) > 2 else host)


def send_pending(limit=50):
    """寄出佇列裡的信；回傳 (寄出, 失敗) 封數。"""
    if not config.SMTP_HOST:
        return 0, 0
    cx = connect()
    sent = failed = 0
    try:
        todo = rows(cx, 'select * from mail_outbox where sent_at is null and attempts<? order by id limit ?', config.MAIL_MAX_ATTEMPTS, limit)
        if not todo:
            return 0, 0
        sender = sender_addr()
        try:
            smtp = smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=30)
        except Exception as e:                     # 連不上：這一批都記一次失敗
            for m in todo:
                cx.execute('update mail_outbox set attempts=attempts+1, last_error=? where id=?', (f'連不上郵件伺服器：{e}', m['id']))
            log.warning('連不上郵件伺服器 %s:%s：%s', config.SMTP_HOST, config.SMTP_PORT, e)
            return 0, len(todo)
        try:
            if config.SMTP_STARTTLS:
                smtp.starttls()
            for m in todo:
                msg = EmailMessage()
                msg['From'] = formataddr(('年報編製系統', sender))
                msg['To'] = m['to_addr']
                msg['Subject'] = m['subject']
                msg['Message-ID'] = make_msgid(domain=sender.split('@')[-1])
                msg.set_content(m['body'])
                try:
                    smtp.send_message(msg)
                    cx.execute('update mail_outbox set sent_at=?, attempts=attempts+1, last_error=null where id=?', (now(), m['id']))
                    sent += 1
                except Exception as e:
                    cx.execute('update mail_outbox set attempts=attempts+1, last_error=? where id=?', (str(e)[:500], m['id']))
                    failed += 1
        finally:
            try:
                smtp.quit()
            except Exception:
                pass
    finally:
        cx.close()
    return sent, failed


def run_worker(stop: threading.Event, daily=None):
    while not stop.is_set():
        try:
            if daily:
                daily()
        except Exception:
            log.exception('每日提醒失敗')
        try:
            send_pending()
        except Exception:
            log.exception('寄送通知信失敗')
        stop.wait(config.MAIL_INTERVAL)


# ---- admin：查看寄送狀況、重寄 ----

from fastapi import APIRouter, Depends  # noqa: E402
from .auth import current_user  # noqa: E402
from .db import tx  # noqa: E402
from .errors import err, need  # noqa: E402
from .perm import can  # noqa: E402

r = APIRouter()


@r.get('/mail-outbox')
def outbox(status: str = 'all', u=Depends(current_user)):
    """最近 200 封通知信。status：all、pending（待寄）、failed（放棄重試）、sent。"""
    need(can(u, 'admin'))
    where = {'all': '1', 'pending': 'sent_at is null and attempts<?', 'failed': 'sent_at is null and attempts>=?', 'sent': 'sent_at is not null'}.get(status)
    if not where:
        raise err(400, 'bad_status', 'status 只能是 all、pending、failed、sent')
    args = (config.MAIL_MAX_ATTEMPTS,) if '?' in where else ()
    cx = connect()
    try:
        out = rows(cx, f'''select m.id, m.event, m.account, u.name, m.to_addr, m.subject, m.created_at, m.sent_at, m.attempts, m.last_error
                           from mail_outbox m left join app_user u on u.account=m.account where {where} order by m.id desc limit 200''', *args)
        stats = row(cx, '''select sum(sent_at is not null) sent, sum(sent_at is null and attempts<?) pending,
                              sum(sent_at is null and attempts>=?) failed from mail_outbox''', config.MAIL_MAX_ATTEMPTS, config.MAIL_MAX_ATTEMPTS)
        return {'mails': out, 'stats': {k: v or 0 for k, v in stats.items()}, 'enabled': bool(config.SMTP_HOST),
                'server': f'{config.SMTP_HOST}:{config.SMTP_PORT}' if config.SMTP_HOST else None, 'sender': sender_addr() if config.SMTP_HOST else None}
    finally:
        cx.close()


@r.post('/mail-outbox/{mid}/retry')
def retry(mid: int, u=Depends(current_user)):
    """放棄重試的信重新排入（例如補上收件人的 email 之後）。"""
    need(can(u, 'admin'))
    with tx() as cx:
        m = row(cx, 'select m.*, u.email from mail_outbox m left join app_user u on u.account=m.account where m.id=?', mid)
        if not m:
            raise err(404, 'not_found', '找不到這封信')
        if m['sent_at']:
            raise err(409, 'already_sent', '這封信已經寄出')
        to = (m['email'] or m['to_addr'] or '').strip()
        if not to:
            raise err(400, 'no_email', '收件人還是沒有 email，請先在帳號管理補上')
        cx.execute('update mail_outbox set to_addr=?, attempts=0, last_error=null where id=?', (to, mid))
    return {'ok': True}
