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


# ---- 簽核關卡的共用動作（章節與整本核定都用） ----

def start_approval(cx, target_type, target_id, ver, by, note, steps):
    aid = cx.execute('insert into approval(target_type,target_id,ver,started_by,started_at,note) values(?,?,?,?,?,?)',
                     (target_type, target_id, ver, by, now(), note)).lastrowid
    for i, a in enumerate(steps, 1):
        cx.execute('insert into approval_step(approval_id,seq,assignee) values(?,?,?)', (aid, i, a))
    return aid


def step_approve(cx, a, st, actor, proxy_for, comment):
    """核可目前這一關；回傳是不是最後一關（整個簽核完成）。"""
    cx.execute("update approval_step set action='approve', acted_by=?, proxy_for=?, comment=?, acted_at=? where id=?",
               (actor, proxy_for, comment, now(), st['id']))
    nxt = row(cx, 'select min(seq) seq from approval_step where approval_id=? and seq>? and action is null', a['id'], st['seq'])['seq']
    if nxt:
        cx.execute('update approval set cur_seq=? where id=?', (nxt, a['id']))
        return False
    cx.execute("update approval set status='approved', ended_at=? where id=?", (now(), a['id']))
    return True


def step_return(cx, a, st, actor, proxy_for, comment):
    cx.execute("update approval_step set action='return', acted_by=?, proxy_for=?, comment=?, acted_at=? where id=?",
               (actor, proxy_for, comment, now(), st['id']))
    cx.execute("update approval set status='returned', ended_at=? where id=?", (now(), a['id']))


def step_extra(cx, a, st, acct, comment):
    """加簽：在目前這一關之前插入一位簽核人；他核可後回到目前這一關。"""
    cx.execute('update approval_step set seq=seq+1 where approval_id=? and seq>=?', (a['id'], st['seq']))
    cx.execute("insert into approval_step(approval_id,seq,assignee,kind,comment) values(?,?,?,'extra',?)",
               (a['id'], st['seq'], acct, comment))


def cancel_approval(cx, a):
    cx.execute("update approval set status='cancelled', ended_at=? where id=?", (now(), a['id']))


def approval_history(cx, target_type, target_id):
    aps = rows(cx, '''select a.id, a.ver, a.status, a.cur_seq, a.started_by, su.name started_by_name, a.started_at, a.ended_at, a.note
                      from approval a left join app_user su on su.account=a.started_by
                      where a.target_type=? and a.target_id=? order by a.id desc''', target_type, target_id)
    for a in aps:
        a['steps'] = rows(cx, '''select st.seq, st.assignee, au.name assignee_name, st.kind, st.action, st.acted_by, bu.name acted_by_name,
                                   st.proxy_for, st.comment, st.acted_at
                                 from approval_step st left join app_user au on au.account=st.assignee
                                 left join app_user bu on bu.account=st.acted_by
                                 where st.approval_id=? order by st.seq''', a['id'])
    return aps


def route_accounts(cx, raw, tokens, submitter):
    """路線（帳號或代稱）→ 實際帳號：相鄰重複合併、送審人自己是第一關時跳過、檢查帳號啟用。"""
    from .errors import err
    out = []
    for x in raw:
        a = tokens.get(x, x)
        if a and (not out or out[-1] != a.lower()):
            out.append(a.lower())
    if out and out[0] == submitter and len(out) > 1:
        out.pop(0)
    for a in out:
        if not row(cx, 'select 1 from app_user where account=? and active=1', a):
            raise err(400, 'bad_route', f'簽核路線上的帳號 {a} 不存在或已停用')
    return out
