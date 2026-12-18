"""整本核定與定版。

1. 各節都已核可後，專案經理「送核定」：建立一個版次（edition，標籤 v1、v2…），記下各節的核可版本，
   並在這時候產生正式 Word 存檔（簽核人看的檔案，就是核定後定版的檔案）。報告進入「核定中」，各節都不能修改。
2. 整本核定的路線：flow_def (報告類型, 'edition')；沒有設定時預設「專案經理的主管」。核可、退回、加簽、代理同章節簽核。
3. 最後一關核可：版次定版（frozen_at，之後由觸發器擋下任何修改），報告與各節變成「已定版」。
4. 退回或抽回：報告回到撰稿中（定版後的修訂則回到修訂中）；各節仍是已核可，要改的由專案經理重新開放。
"""
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel
from urllib.parse import quote
from .audit import log
from .auth import current_user
from .db import connect, jd, jl, row, rows, tx
from .errors import err, need
from .files import attachment_path, store
from .flow import (acting, approval_history, cancel_approval, current_step, now, principals, route_accounts,
                   start_approval, step_approve, step_extra, step_return)
from .perm import can
from .reports import _report, _user, build_report

r = APIRouter()
TOKENS = {'$owner': '專案經理', '$owner_manager': '專案經理的主管'}
DEFAULT = ['$owner_manager']
DOCX_MIME = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'


class Note(BaseModel):
    comment: str | None = None


class Extra(BaseModel):
    account: str
    comment: str | None = None


def _comment(b):
    return (b.comment or '').strip() or None


def _ip(request):
    return request.client and request.client.host


def route(cx, rep, submitter):
    f = row(cx, "select steps from flow_def where report_type=? and scope='edition' and dept_code is null", rep['report_type'])
    raw = jl(f['steps']) if f else DEFAULT
    mgr = row(cx, 'select manager from app_user where account=?', rep['owner'])['manager']
    if '$owner_manager' in raw and not mgr:
        raise err(400, 'bad_route', '專案經理沒有設定主管：請 admin 在帳號管理設定主管，或在簽核路線設定這類報告的整本核定路線')
    try:
        out = route_accounts(cx, raw, {'$owner': rep['owner'], '$owner_manager': mgr}, submitter)
    except HTTPException as e:
        raise err(400, 'bad_route', e.detail['message'] + '，請 admin 調整整本核定路線或主管')
    if not out:
        raise err(400, 'bad_route', '整本核定路線沒有簽核人')
    return out


def _not_ready(cx, rid):
    """還沒核可（或核可後又改過）的節。"""
    return rows(cx, '''select s.code, s.title, s.status from section s join chapter c on c.id=s.chapter_id
                       where c.report_id=? and not (s.status='approved' and s.approved_ver=s.current_ver)
                       order by c.seq, s.seq''', rid)


def _open(cx, rid):
    return row(cx, '''select a.*, e.label, e.report_id from approval a join edition e on e.id=a.target_id
                      where a.target_type='edition' and a.status='pending' and e.report_id=?''', rid)


def _back_status(cx, rid):
    """退回或抽回後回到的狀態：還沒定版過是撰稿中，定版後的修訂是修訂中。"""
    return 'revising' if row(cx, 'select 1 from edition where report_id=? and frozen_at is not null', rid) else 'drafting'


@r.get('/reports/{rid}/editions')
def editions(rid: int, u=Depends(current_user)):
    """版次與整本核定紀錄；送核定前的檢查（哪些節還沒核可、路線預覽）。"""
    cx = connect()
    try:
        rep = _report(cx, u, rid)
        eds = rows(cx, 'select id, label, docx_sha256 is not null has_docx, frozen_at from edition where report_id=? order by id desc', rid)
        for e in eds:
            e['approvals'] = approval_history(cx, 'edition', e['id'])
            e['can_download'] = _can_download(cx, u, rep, e['id'])
        a = _open(cx, rid)
        cur = None
        if a:
            st = current_step(cx, a['id'])
            ok, proxy = acting(cx, u['account'], st)
            who = st and row(cx, 'select name from app_user where account=?', st['assignee'])
            cur = {'edition_id': a['target_id'], 'label': a['label'], 'assignee': st and st['assignee'],
                   'assignee_name': who and who['name'], 'can_approve': ok, 'proxy_for': proxy}
        res = {'editions': eds, 'current': cur, 'not_ready': None, 'route': None}
        if can(u, 'report.submit', rep):
            res['not_ready'] = _not_ready(cx, rid)
            try:
                steps = route(cx, rep, u['account'])
                names = {x['account']: x['name'] for x in rows(cx, f'select account, name from app_user where account in ({",".join("?" * len(steps))})', *steps)}
                res['route'] = {'steps': [{'account': s, 'name': names.get(s, s)} for s in steps], 'error': None}
            except HTTPException as e:
                res['route'] = {'steps': [], 'error': e.detail['message']}
        return res
    finally:
        cx.close()


@r.post('/reports/{rid}/submit')
def submit(rid: int, b: Note, request: Request, u=Depends(current_user)):
    with tx() as cx:
        rep = _report(cx, u, rid)
        need(can(u, 'report.submit', rep), '只有專案經理可以送核定，而且報告要在撰稿中或修訂中')
        if bad := _not_ready(cx, rid):
            raise err(409, 'not_ready', f'還有 {len(bad)} 節沒有核可：' + '、'.join(f"{s['code'] or ''} {s['title']}".strip() for s in bad[:5])
                      + ('…' if len(bad) > 5 else ''))
        steps = route(cx, rep, u['account'])
        vers = {x['id']: x['approved_ver'] for x in rows(cx, '''select s.id, s.approved_ver from section s join chapter c on c.id=s.chapter_id
                                                                 where c.report_id=?''', rid)}
        n = row(cx, 'select count(*) n from edition where report_id=?', rid)['n'] + 1
        label = f'v{n}'
        data = build_report(cx, rep, vers)                     # 正式版：沒有「草稿」頁首
        sha = store(cx, data, f"{rep['title']}-{label}.docx", DOCX_MIME, u['account'])
        eid = cx.execute('insert into edition(report_id,label,section_vers,docx_sha256) values(?,?,?,?)',
                         (rid, label, jd({str(k): v for k, v in vers.items()}), sha)).lastrowid
        aid = start_approval(cx, 'edition', eid, n, u['account'], _comment(b), steps)
        cx.execute("update report set status='approving' where id=?", (rid,))
        log(cx, u['account'], 'report_submit', 'report', rid,
            {'edition': eid, 'label': label, 'approval': aid, 'route': steps, 'comment': _comment(b)}, _ip(request))
    return editions(rid, u)


def _act(cx, u, eid):
    e = row(cx, 'select * from edition where id=?', eid)
    if not e:
        raise err(404, 'not_found', '找不到這個版次')
    rep = _report(cx, u, e['report_id'])
    a = row(cx, "select * from approval where target_type='edition' and target_id=? and status='pending'", eid)
    st = a and current_step(cx, a['id'])
    ok, proxy = acting(cx, u['account'], st)
    need(ok, '目前不是由你核定這份報告')
    return rep, e, a, st, proxy


@r.post('/editions/{eid}/approve')
def approve(eid: int, b: Note, request: Request, u=Depends(current_user)):
    with tx() as cx:
        rep, e, a, st, proxy = _act(cx, u, eid)
        final = step_approve(cx, a, st, u['account'], proxy, _comment(b))
        if final:
            cx.execute('update edition set frozen_at=? where id=?', (now(), eid))
            cx.execute("update report set status='frozen' where id=?", (rep['id'],))
            cx.execute("update section set status='frozen', lock_by=null, lock_at=null where chapter_id in (select id from chapter where report_id=?)",
                       (rep['id'],))
        log(cx, u['account'], 'edition_approve', 'report', rep['id'],
            {'edition': eid, 'label': e['label'], 'seq': st['seq'], 'proxy_for': proxy, 'final': final, 'comment': _comment(b)}, _ip(request))
        rid = rep['id']
    return _after(rid, u)


@r.post('/editions/{eid}/return')
def return_(eid: int, b: Note, request: Request, u=Depends(current_user)):
    need(_comment(b), '退回請填寫原因', 400, 'comment_required')
    with tx() as cx:
        rep, e, a, st, proxy = _act(cx, u, eid)
        step_return(cx, a, st, u['account'], proxy, _comment(b))
        cx.execute('update report set status=? where id=?', (_back_status(cx, rep['id']), rep['id']))
        log(cx, u['account'], 'edition_return', 'report', rep['id'],
            {'edition': eid, 'label': e['label'], 'seq': st['seq'], 'proxy_for': proxy, 'comment': _comment(b)}, _ip(request))
        rid = rep['id']
    return _after(rid, u)


@r.post('/editions/{eid}/extra')
def extra(eid: int, b: Extra, request: Request, u=Depends(current_user)):
    acct = b.account.strip().lower()
    with tx() as cx:
        rep, e, a, st, proxy = _act(cx, u, eid)
        _user(cx, acct)
        if acct == st['assignee']:
            raise err(400, 'bad_user', '加簽對象不能是目前這一關的簽核人')
        step_extra(cx, a, st, acct, _comment(b))
        log(cx, u['account'], 'edition_extra', 'report', rep['id'],
            {'edition': eid, 'label': e['label'], 'before': st['assignee'], 'extra': acct, 'proxy_for': proxy, 'comment': _comment(b)}, _ip(request))
        rid = rep['id']
    return _after(rid, u)


@r.post('/reports/{rid}/withdraw')
def withdraw(rid: int, b: Note, request: Request, u=Depends(current_user)):
    with tx() as cx:
        rep = _report(cx, u, rid)
        need(can(u, 'report.withdraw', rep), '只有專案經理可以抽回核定中的報告')
        a = _open(cx, rid)
        cancel_approval(cx, a)
        cx.execute('update report set status=? where id=?', (_back_status(cx, rid), rid))
        log(cx, u['account'], 'report_withdraw', 'report', rid, {'edition': a['target_id'], 'label': a['label'], 'comment': _comment(b)}, _ip(request))
    return editions(rid, u)


def _after(rid, u):
    """簽核人簽完後可能就看不到這份報告了（不是專案經理、也不再是目前關卡）。"""
    cx = connect()
    try:
        rep = row(cx, 'select id, status from report where id=?', rid)
        return {'report_id': rid, 'status': rep['status']}
    finally:
        cx.close()


def _can_download(cx, u, rep, eid):
    """專案經理；目前輪到的簽核人（含代理）；簽過這個版次的人。admin 不看內容。"""
    if rep['owner'] == u['account']:
        return True
    who = principals(cx, u['account'])
    q = ",".join("?" * len(who))
    return bool(row(cx, f'''select 1 from approval a join approval_step st on st.approval_id=a.id
                            where a.target_type='edition' and a.target_id=?
                              and ((a.status='pending' and st.seq=a.cur_seq and st.action is null and st.assignee in ({q}))
                                   or st.acted_by=?)''', eid, *who, u['account']))


@r.get('/editions/{eid}/document.docx')
def document(eid: int, request: Request, u=Depends(current_user)):
    cx = connect()
    try:
        e = row(cx, 'select * from edition where id=?', eid)
        if not e:
            raise err(404, 'not_found', '找不到這個版次')
        rep = row(cx, 'select * from report where id=?', e['report_id'])
        if not _can_download(cx, u, rep, eid):
            _report(cx, u, rep['id'])              # 看不到報告的回 404，不透露存在
            need(False, '只有專案經理與這個版次的簽核人可以下載')
    finally:
        cx.close()
    if not (e['docx_sha256'] and attachment_path(e['docx_sha256']).is_file()):
        raise err(404, 'not_found', '找不到這個版次的檔案')
    with tx() as cx:
        log(cx, u['account'], 'report_export', 'report', rep['id'], {'mode': 'edition', 'edition': eid, 'label': e['label']}, _ip(request))
    name = f"{rep['title']}-{e['label']}{'' if e['frozen_at'] else '-核定中'}.docx"
    return FileResponse(attachment_path(e['docx_sha256']), media_type=DOCX_MIME,
                        headers={'Content-Disposition': f"attachment; filename*=UTF-8''{quote(name)}"})
