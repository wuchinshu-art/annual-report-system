"""簽核與編輯鎖共用的查詢：代理、目前關卡、鎖的狀態。reports.py 與 approvals.py 都用。"""
from datetime import date, datetime, timedelta, timezone
from . import config
from .db import row, rows


def now():
    return datetime.now(timezone.utc).isoformat()


def principals(cx, acct):
    """acct 今天可以代為簽核的帳號（含自己）。proxy.end_at 為不含當天的結束日。"""
    today = date.today().isoformat()
    return [acct] + [x['account'] for x in rows(cx, 'select account from proxy where proxy_account=? and start_at<=? and end_at>?',
                                                 acct, today, today)]


def open_approval(cx, sid):
    return row(cx, "select * from approval where target_type='section' and target_id=? and status='pending'", sid)


def current_step(cx, aid):
    return row(cx, '''select st.* from approval_step st join approval a on a.id=st.approval_id
                      where a.id=? and st.seq=a.cur_seq and st.action is null''', aid)


def acting(cx, acct, step):
    """acct 能不能簽這一關：本人，或今天的代理人。回傳 (可以, 代理的對象)。"""
    if not step:
        return False, None
    if step['assignee'] == acct:
        return True, None
    return (True, step['assignee']) if step['assignee'] in principals(cx, acct) else (False, None)


def lock_live(s):
    if not (s.get('lock_by') and s.get('lock_at')):
        return False
    return datetime.fromisoformat(s['lock_at']) > datetime.now(timezone.utc) - timedelta(minutes=config.LOCK_TTL_MIN)


def lock_info(cx, s, acct):
    if not lock_live(s):
        return None
    u = row(cx, 'select name from app_user where account=?', s['lock_by'])
    return {'by': s['lock_by'], 'name': u['name'] if u else s['lock_by'], 'at': s['lock_at'], 'mine': s['lock_by'] == acct}
