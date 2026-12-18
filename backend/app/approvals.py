"""章節簽核（送審、核可、退回、加簽、抽回、重新開放）、編輯鎖、代理人、待簽清單。

簽核路線：flow_def 有 (報告類型, 'section', 部門) 或 (報告類型, 'section', 不分部門) 的設定就照它，
steps 是帳號清單，可用 "$reviewer"（該節審稿人）與 "$owner"（專案經理）代稱；沒有設定時預設「審稿人 → 專案經理」。
相鄰重複的關卡合併；送審人自己就是第一關時跳過（不自己簽自己）。
"""
from datetime import date, timedelta
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from .audit import log
from .auth import current_user
from .db import connect, jl, row, rows, tx
from .errors import err, need
from .flow import (approval_history, cancel_approval, current_step, lock_info, now, principals, route_accounts,
                   start_approval, step_approve, step_extra, step_return)
from .notify import queue, section_label
from .perm import can
from .reports import _hold_lock, _section, _user

r = APIRouter()


class Note(BaseModel):
    comment: str | None = None


class Extra(BaseModel):
    account: str
    comment: str | None = None


class ProxyIn(BaseModel):
    proxy_account: str
    start_date: date
    end_date: date
    account: str | None = None      # admin 替別人設定


def _ip(request):
    return request.client and request.client.host


def _comment(b):
    return (b.comment or '').strip() or None


def _route(cx, rep, s, submitter):
    f = row(cx, "select steps from flow_def where report_type=? and scope='section' and dept_code is ? ", rep['report_type'], s['dept_code']) \
        or row(cx, "select steps from flow_def where report_type=? and scope='section' and dept_code is null", rep['report_type'])
    raw = jl(f['steps']) if f else ['$reviewer', '$owner']
    try:
        out = route_accounts(cx, raw, {'$reviewer': s['reviewer'], '$owner': rep['owner']}, submitter)
    except HTTPException as e:
        raise err(400, 'bad_route', e.detail['message'] + '，請專案經理調整審稿人')
    if not out:
        raise err(400, 'bad_route', '沒有簽核人，請先指派審稿人')
    return out


def _say(u, b, text):
    c = _comment(b)
    return [text] + ([f'意見：{c}'] if c else [])


def _to_current(cx, rep, s, aid, u, event, lines):
    """通知目前這一關的簽核人（含今天的代理人）。"""
    st = current_step(cx, aid)
    if st:
        queue(cx, event, [st['assignee']], f'待簽：{section_label(s, rep)}', lines, f"/sections/{s['id']}", u['account'], with_proxies=True)


def _result(cx, sid):
    """動作後的狀態。不再檢查讀取權限：代理人或加簽人簽完後就看不到這一節了。"""
    s = row(cx, 'select id, status, current_ver, approved_ver from section where id=?', sid)
    a = row(cx, "select id, ver from approval where target_type='section' and target_id=? and status='pending'", sid)
    st = a and current_step(cx, a['id'])
    s['approval'] = st and {'id': a['id'], 'ver': a['ver'], 'assignee': st['assignee']}
    return s


@r.get('/sections/{sid}/route')
def route(sid: int, u=Depends(current_user)):
    """送審前預覽：依目前的審稿人與簽核路線，這一節送審後會經過哪些人。"""
    cx = connect()
    try:
        rep, s = _section(cx, u, sid)
        need(can(u, 'section.submit', rep, s), '只有撰稿人或專案經理可以送審草稿')
        try:
            steps = _route(cx, rep, s, u['account'])
        except Exception as e:                       # 路線有問題時回說明，不擋畫面
            return {'steps': [], 'error': getattr(e, 'detail', {}).get('message', str(e))}
        names = {x['account']: x['name'] for x in rows(cx, f'select account, name from app_user where account in ({",".join("?" * len(steps))})', *steps)}
        return {'steps': [{'account': a, 'name': names.get(a, a)} for a in steps], 'error': None}
    finally:
        cx.close()


@r.post('/sections/{sid}/submit')
def submit(sid: int, b: Note, request: Request, u=Depends(current_user)):
    with tx() as cx:
        rep, s = _section(cx, u, sid)
        need(can(u, 'section.submit', rep, s), '只有撰稿人或專案經理可以送審草稿')
        _hold_lock(cx, u, s)                 # 別人正在編輯時不能送審
        steps = _route(cx, rep, s, u['account'])
        aid = start_approval(cx, 'section', sid, s['current_ver'], u['account'], _comment(b), steps)
        cx.execute("update section set status='submitted', lock_by=null, lock_at=null where id=?", (sid,))
        _to_current(cx, rep, s, aid, u, 'submit', _say(u, b, f"{u['name']} 送審「{section_label(s, rep)}」（v{s['current_ver']}），請簽核。"))
        log(cx, u['account'], 'section_submit', 'section', sid, {'approval': aid, 'ver': s['current_ver'], 'route': steps, 'comment': _comment(b)}, _ip(request))
        return _result(cx, sid)


def _act_ctx(cx, u, sid):
    rep, s = _section(cx, u, sid)
    need(can(u, 'section.approve', rep, s), '目前不是由你簽核這一節')
    a = s['_approval']
    return rep, s, a, current_step(cx, a['id'])


@r.post('/sections/{sid}/approve')
def approve(sid: int, b: Note, request: Request, u=Depends(current_user)):
    with tx() as cx:
        rep, s, a, st = _act_ctx(cx, u, sid)
        final = step_approve(cx, a, st, u['account'], s['_proxy_for'], _comment(b))
        if final:
            cx.execute("update section set status='approved', approved_ver=? where id=?", (a['ver'], sid))
            queue(cx, 'approved', [a['started_by'], s['writer']], f'已核可：{section_label(s, rep)}',
                  _say(u, b, f"「{section_label(s, rep)}」（v{a['ver']}）已完成簽核，最後由 {u['name']} 核可。"), f'/sections/{sid}', u['account'])
        else:
            _to_current(cx, rep, s, a['id'], u, 'next', _say(u, b, f"{u['name']} 已核可「{section_label(s, rep)}」（v{a['ver']}），輪到你簽核。"))
        log(cx, u['account'], 'section_approve', 'section', sid,
            {'approval': a['id'], 'seq': st['seq'], 'proxy_for': s['_proxy_for'], 'final': final, 'comment': _comment(b)}, _ip(request))
        return _result(cx, sid)


@r.post('/sections/{sid}/return')
def return_(sid: int, b: Note, request: Request, u=Depends(current_user)):
    need(_comment(b), '退回請填寫原因', 400, 'comment_required')
    with tx() as cx:
        rep, s, a, st = _act_ctx(cx, u, sid)
        step_return(cx, a, st, u['account'], s['_proxy_for'], _comment(b))
        cx.execute("update section set status='draft' where id=?", (sid,))
        queue(cx, 'returned', [a['started_by'], s['writer']], f'退回：{section_label(s, rep)}',
              [f"{u['name']} 退回「{section_label(s, rep)}」（v{a['ver']}），請修改後再送審。", f'退回原因：{_comment(b)}'], f'/sections/{sid}', u['account'])
        log(cx, u['account'], 'section_return', 'section', sid,
            {'approval': a['id'], 'seq': st['seq'], 'proxy_for': s['_proxy_for'], 'comment': _comment(b)}, _ip(request))
        return _result(cx, sid)


@r.post('/sections/{sid}/extra')
def extra(sid: int, b: Extra, request: Request, u=Depends(current_user)):
    """加簽：在目前這一關之前插入一位簽核人；他核可後回到目前這一關。"""
    acct = b.account.strip().lower()
    with tx() as cx:
        rep, s, a, st = _act_ctx(cx, u, sid)
        _user(cx, acct)
        if acct == st['assignee']:
            raise err(400, 'bad_user', '加簽對象不能是目前這一關的簽核人')
        step_extra(cx, a, st, acct, _comment(b))
        _to_current(cx, rep, s, a['id'], u, 'extra', _say(u, b, f"{u['name']} 請你加簽「{section_label(s, rep)}」（v{a['ver']}），你核可後會回到原本這一關。"))
        log(cx, u['account'], 'section_extra', 'section', sid,
            {'approval': a['id'], 'before': st['assignee'], 'extra': acct, 'proxy_for': s['_proxy_for'], 'comment': _comment(b)}, _ip(request))
        return _result(cx, sid)


@r.post('/sections/{sid}/withdraw')
def withdraw(sid: int, b: Note, request: Request, u=Depends(current_user)):
    with tx() as cx:
        rep, s = _section(cx, u, sid)
        need(can(u, 'section.withdraw', rep, s), '只有送審人或專案經理可以抽回')
        a = s['_approval']
        st = current_step(cx, a['id'])
        cancel_approval(cx, a)
        if st:
            queue(cx, 'withdrawn', [st['assignee']], f'已抽回：{section_label(s, rep)}',
                  [f"{u['name']} 已抽回「{section_label(s, rep)}」，不必再簽核。"], f'/sections/{sid}', u['account'], with_proxies=True)
        cx.execute("update section set status='draft' where id=?", (sid,))
        log(cx, u['account'], 'section_withdraw', 'section', sid, {'approval': a['id'], 'comment': _comment(b)}, _ip(request))
        return _result(cx, sid)


@r.post('/sections/{sid}/reopen')
def reopen(sid: int, b: Note, request: Request, u=Depends(current_user)):
    with tx() as cx:
        rep, s = _section(cx, u, sid)
        need(can(u, 'section.reopen', rep, s), '只有專案經理可以重新開放已核可的節')
        cx.execute("update section set status='draft' where id=?", (sid,))     # approved_ver 保留，作為上一次核可的版本
        log(cx, u['account'], 'section_reopen', 'section', sid, {'approved_ver': s['approved_ver'], 'comment': _comment(b)}, _ip(request))
        return _result(cx, sid)


@r.get('/sections/{sid}/approvals')
def history(sid: int, u=Depends(current_user)):
    cx = connect()
    try:
        rep, s = _section(cx, u, sid)
        need(can(u, 'section.read', rep, s))
        return approval_history(cx, 'section', sid)
    finally:
        cx.close()


# ---- 編輯鎖 ----

@r.post('/sections/{sid}/lock')
def lock(sid: int, u=Depends(current_user)):
    """取得或續約編輯鎖；編輯頁開著時每幾分鐘呼叫一次。"""
    with tx() as cx:
        rep, s = _section(cx, u, sid)
        need(can(u, 'section.edit', rep, s), '你不能編輯這一節')
        first = s['lock_by'] != u['account'] or not lock_info(cx, s, u['account'])
        _hold_lock(cx, u, s)
        if first:
            log(cx, u['account'], 'section_lock', 'section', sid)
        s = row(cx, 'select * from section where id=?', sid)
        return {'lock': lock_info(cx, s, u['account'])}


@r.delete('/sections/{sid}/lock')
def unlock(sid: int, request: Request, u=Depends(current_user)):
    """釋放自己的鎖；專案經理或 admin 可以強制解除別人的鎖。"""
    with tx() as cx:
        rep, s = _section(cx, u, sid)
        info = lock_info(cx, s, u['account'])
        if not info:
            return {'lock': None}
        if not info['mine']:
            need(can(u, 'section.unlock', rep, s), f"{info['name']} 正在編輯；只有專案經理或 admin 可以強制解除")
        cx.execute('update section set lock_by=null, lock_at=null where id=?', (sid,))
        log(cx, u['account'], 'section_unlock' if info['mine'] else 'section_unlock_force', 'section', sid,
            None if info['mine'] else {'holder': info['by']}, _ip(request))
    return {'lock': None}


# ---- 待簽清單 ----

@r.get('/inbox')
def inbox(u=Depends(current_user)):
    cx = connect()
    try:
        who = principals(cx, u['account'])
        q = f'''select a.id approval_id, a.ver, a.started_by, su.name started_by_name, a.started_at,
                  st.assignee, st.kind, s.id section_id, s.code, s.title, s.dept_code, s.due_date,
                  r.id report_id, r.title report_title
                from approval a join approval_step st on st.approval_id=a.id and st.seq=a.cur_seq and st.action is null
                join section s on s.id=a.target_id join chapter c on c.id=s.chapter_id join report r on r.id=c.report_id
                left join app_user su on su.account=a.started_by
                where a.target_type='section' and a.status='pending' and st.assignee in ({",".join("?" * len(who))})
                order by a.started_at'''
        out = rows(cx, q, *who)
        for x in out:
            x['proxy_for'] = None if x['assignee'] == u['account'] else x['assignee']
        mine = rows(cx, '''select a.id approval_id, s.id section_id, s.code, s.title, r.title report_title, a.started_at,
                             st.assignee, au.name assignee_name
                           from approval a join approval_step st on st.approval_id=a.id and st.seq=a.cur_seq
                           join section s on s.id=a.target_id join chapter c on c.id=s.chapter_id join report r on r.id=c.report_id
                           left join app_user au on au.account=st.assignee
                           where a.target_type='section' and a.status='pending' and a.started_by=? order by a.started_at''', u['account'])
        reps = rows(cx, f'''select a.id approval_id, e.id edition_id, e.label, a.started_by, su.name started_by_name, a.started_at,
                              st.assignee, st.kind, r.id report_id, r.title report_title
                            from approval a join approval_step st on st.approval_id=a.id and st.seq=a.cur_seq and st.action is null
                            join edition e on e.id=a.target_id join report r on r.id=e.report_id
                            left join app_user su on su.account=a.started_by
                            where a.target_type='edition' and a.status='pending' and st.assignee in ({",".join("?" * len(who))})
                            order by a.started_at''', *who)
        for x in reps:
            x['proxy_for'] = None if x['assignee'] == u['account'] else x['assignee']
        return {'todo': out, 'submitted': mine, 'reports': reps}
    finally:
        cx.close()


# ---- 代理人 ----

def _proxy_out(cx, where, *a):
    out = rows(cx, f'''select p.id, p.account, au.name account_name, p.proxy_account, pu.name proxy_name, p.start_at, p.end_at
                       from proxy p left join app_user au on au.account=p.account left join app_user pu on pu.account=p.proxy_account
                       where {where} order by p.start_at desc''', *a)
    for p in out:
        p['start_date'] = p.pop('start_at')
        p['end_date'] = (date.fromisoformat(p.pop('end_at')) - timedelta(days=1)).isoformat()
    return out


@r.get('/proxies')
def proxies(u=Depends(current_user)):
    """我設定的代理人、我代理別人的；admin 另外看得到全部。"""
    cx = connect()
    try:
        today = date.today().isoformat()
        res = {'mine': _proxy_out(cx, 'p.account=? and p.end_at>?', u['account'], today),
               'for_others': _proxy_out(cx, 'p.proxy_account=? and p.end_at>?', u['account'], today)}
        if can(u, 'admin'):
            res['all'] = _proxy_out(cx, 'p.end_at>?', today)
        return res
    finally:
        cx.close()


@r.post('/proxies', status_code=201)
def add_proxy(b: ProxyIn, request: Request, u=Depends(current_user)):
    acct = (b.account or u['account']).lower()
    pa = b.proxy_account.strip().lower()
    need(acct == u['account'] or can(u, 'admin'), '只有 admin 可以替別人設定代理人')
    if b.end_date < b.start_date:
        raise err(400, 'bad_dates', '結束日不能早於開始日')
    if pa == acct:
        raise err(400, 'bad_user', '代理人不能是自己')
    with tx() as cx:
        _user(cx, acct)
        _user(cx, pa)
        pid = cx.execute('insert into proxy(account,proxy_account,start_at,end_at) values(?,?,?,?)',
                         (acct, pa, b.start_date.isoformat(), (b.end_date + timedelta(days=1)).isoformat())).lastrowid
        log(cx, u['account'], 'proxy_add', 'proxy', pid,
            {'account': acct, 'proxy_account': pa, 'start': b.start_date.isoformat(), 'end': b.end_date.isoformat()}, _ip(request))
    return {'id': pid}


@r.delete('/proxies/{pid}')
def del_proxy(pid: int, request: Request, u=Depends(current_user)):
    with tx() as cx:
        p = row(cx, 'select * from proxy where id=?', pid)
        if not p:
            raise err(404, 'not_found', '找不到代理設定')
        need(p['account'] == u['account'] or can(u, 'admin'), '只能刪除自己的代理設定')
        cx.execute('delete from proxy where id=?', (pid,))
        log(cx, u['account'], 'proxy_delete', 'proxy', pid, {'account': p['account'], 'proxy_account': p['proxy_account']}, _ip(request))
    return {'ok': True}
