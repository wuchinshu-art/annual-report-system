import hashlib
from datetime import date
from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from pydantic import BaseModel
from .audit import log
from .auth import current_user
from .db import connect, jd, jl, row, rows, tx
from .errors import err, need
from .diff import diff
from .carry import carry_content, last_frozen, load_source, match
from .export_docx import build
from .files import attachment_path
from .notify import queue, section_label
from .flow import acting, current_step, lock_info, lock_live, now, open_approval, principals
from .perm import caps, can
from .report_types import names, require_active

r = APIRouter()
R_ACTS = ('report.view', 'report.manage', 'report.reassign', 'report.delete', 'report.export', 'report.submit', 'report.withdraw', 'report.revise', 'report.cancel_revision')
S_ACTS = ('section.read', 'section.edit', 'section.submit', 'section.withdraw', 'section.reopen', 'section.unlock', 'section.attach')


class ReportIn(BaseModel):
    template_id: int
    year: int
    title: str | None = None
    due_date: date | None = None
    owner: str | None = None
    prev_report_id: int | None = None      # 以這份報告最後一次定版的內容當底稿


class ReportPatch(BaseModel):
    title: str | None = None
    due_date: date | None = None
    owner: str | None = None


class Assign(BaseModel):
    dept_code: str | None = None
    writer: str | None = None
    reviewer: str | None = None
    due_date: date | None = None


class Restore(BaseModel):
    ver: int
    base_ver: int


class Content(BaseModel):
    base_ver: int
    content: dict
    milestone: str = 'manual'


def _report(cx, u, rid):
    rep = row(cx, 'select r.*, u.name owner_name, t.name template_name from report r join app_user u on u.account=r.owner '
                  'join template t on t.id=r.template_id where r.id=?', rid)
    if not rep:
        raise err(404, 'not_found', '找不到報告')
    rep['_assigned'] = bool(row(cx, 'select 1 from section s join chapter c on c.id=s.chapter_id '
                                    'where c.report_id=? and ? in (s.writer, s.reviewer)', rid, u['account'])) \
        or _approving(cx, u, rid)
    need(can(u, 'report.view', rep), '這份報告不是你的', 404, 'not_found')  # 不透露別人報告存在
    return rep


def _approving(cx, u, rid):
    """u（或 u 代理的人）是不是這份報告某一節、或整本核定目前關卡的簽核人。"""
    who = principals(cx, u['account'])
    q = ",".join("?" * len(who))
    return bool(row(cx, f'''select 1 from approval a join approval_step st on st.approval_id=a.id and st.seq=a.cur_seq and st.action is null
                            join section s on s.id=a.target_id join chapter c on c.id=s.chapter_id
                            where a.target_type='section' and a.status='pending' and c.report_id=? and st.assignee in ({q})
                            union all
                            select 1 from approval a join approval_step st on st.approval_id=a.id and st.seq=a.cur_seq and st.action is null
                            join edition e on e.id=a.target_id
                            where a.target_type='edition' and a.status='pending' and e.report_id=? and st.assignee in ({q})''',
                    rid, *who, rid, *who))


def _section(cx, u, sid):
    s = row(cx, 'select s.*, c.report_id from section s join chapter c on c.id=s.chapter_id where s.id=?', sid)
    if not s:
        raise err(404, 'not_found', '找不到章節')
    rep = _report(cx, u, s['report_id'])
    a = open_approval(cx, sid)
    s['_approval'] = a
    s['_started_by'] = a and a['started_by']
    s['_approver'], s['_proxy_for'] = acting(cx, u['account'], a and current_step(cx, a['id']))
    return rep, s


def _clean(s):
    for k in [k for k in s if k.startswith('_')]:
        s.pop(k)
    return s


def _pm(cx, account, u):
    """專案經理必須是啟用中、有 pm（或 admin）角色的帳號；admin 指定沒有 pm 角色的帳號時自動加上 pm。"""
    p = row(cx, 'select roles, active from app_user where account=?', account)
    if not (p and p['active']):
        raise err(400, 'bad_owner', '專案經理必須是啟用中的帳號')
    roles = set(jl(p['roles']))
    if roles & {'pm', 'admin'}:
        return
    if not can(u, 'admin'):
        raise err(400, 'bad_owner', '專案經理必須是有 pm 角色的帳號')
    cx.execute('update app_user set roles=? where account=?', (jd(sorted(roles | {'pm'})), account))
    log(cx, u['account'], 'user_update', 'user', None, {'account': account, 'roles': sorted(roles | {'pm'}), 'reason': '指定為專案經理'})


def _user(cx, account):
    if account and not row(cx, 'select 1 from app_user where account=? and active=1', account):
        raise err(400, 'bad_user', f'找不到啟用中的帳號 {account}')


def _out(u, rep, types=None):
    rep['can'] = caps(u, R_ACTS, rep)
    rep['type_name'] = (types if types is not None else names()).get(rep['report_type'], rep['report_type'])
    rep.pop('_assigned', None)
    return rep


@r.get('/reports')
def list_reports(u=Depends(current_user)):
    cx = connect()
    try:
        q = '''select r.*, u.name owner_name, t.name template_name,
                 (select count(*) from section s join chapter c on c.id=s.chapter_id where c.report_id=r.id) sections,
                 (select count(*) from section s join chapter c on c.id=s.chapter_id where c.report_id=r.id and s.writer is not null) assigned,
                 exists(select 1 from section s join chapter c on c.id=s.chapter_id where c.report_id=r.id and ? in (s.writer,s.reviewer)) _assigned
               from report r join app_user u on u.account=r.owner join template t on t.id=r.template_id'''
        out = [rep for rep in rows(cx, q + ' order by r.year desc, r.id desc', u['account']) if can(u, 'report.view', rep)]
        types = names(cx)
        return [_out(u, rep, types) for rep in out]
    finally:
        cx.close()


@r.post('/reports', status_code=201)
def create_report(b: ReportIn, request: Request, u=Depends(current_user)):
    need(can(u, 'report.create'), '只有 admin 或專案經理可以建立報告')
    owner = (b.owner or u['account']).lower()
    need(owner == u['account'] or can(u, 'admin'), '只有 admin 可以替別人建立報告')
    with tx() as cx:
        _pm(cx, owner, u)
        t = row(cx, 'select * from template where id=? and active=1', b.template_id)
        if not t:
            raise err(400, 'bad_template', '範本不存在或已停用')
        tname = require_active(cx, t['report_type'])['name']
        if row(cx, 'select 1 from report where report_type=? and year=?', t['report_type'], b.year):
            raise err(409, 'duplicate', f'{b.year} 年的{tname}已經建立過')
        title = b.title or f'{b.year} 年{tname}'
        src = b.prev_report_id and load_source(cx, u, b.prev_report_id, t['report_type'], b.year)
        rid = cx.execute('insert into report(report_type,year,title,template_id,owner,due_date,prev_report_id) values(?,?,?,?,?,?,?)',
                         (t['report_type'], b.year, title, t['id'], owner, b.due_date and b.due_date.isoformat(), b.prev_report_id)).lastrowid
        carried, missing = 0, []
        for ci, ch in enumerate(jl(t['structure']), 1):
            cid = cx.execute('insert into chapter(report_id,seq,title,guide) values(?,?,?,?)',
                             (rid, ci, ch['title'], ch['guide'])).lastrowid
            for si, s in enumerate(ch['sections'], 1):
                m = src and match(src, ch['title'], s)
                sid = cx.execute('insert into section(chapter_id,seq,code,title,guide,kind,dept_code,current_ver,prev_section_id) values(?,?,?,?,?,?,?,1,?)',
                                 (cid, si, s['code'], s['title'], s['guide'], s['kind'], s['dept'], m and m['id'])).lastrowid
                if m:
                    _version(cx, sid, 1, carry_content(cx, m['content'], m['id'], sid, u['account']), 'carry', u['account'])
                    carried += 1
                else:
                    _version(cx, sid, 1, s['content'], 'template', u['account'])
                    if src and s['kind'] == 'rich':
                        missing.append(f"{s['code'] or ''} {s['title']}".strip())
        detail = {'title': title, 'owner': owner, 'template_id': t['id']}
        if src:
            detail['carry'] = {'from': b.prev_report_id, 'edition': src['edition'], 'sections': carried, 'missing': missing}
        log(cx, u['account'], 'report_create', 'report', rid, detail, request.client and request.client.host)
    out = get_report(rid, u)
    if src:
        out['carry'] = {'from_title': src['report']['title'], 'edition': src['edition'], 'sections': carried, 'missing': missing}
    return out


def _hold_lock(cx, u, s):
    """別人持有有效的鎖就擋下；否則（沒鎖、鎖過期、自己的鎖）由 u 取得或續約。"""
    if lock_live(s) and s['lock_by'] != u['account']:
        who = lock_info(cx, s, u['account'])
        raise err(423, 'locked', f"{who['name']}（{who['by']}）正在編輯這一節，請稍後再試")
    cx.execute('update section set lock_by=?, lock_at=? where id=?', (u['account'], now(), s['id']))


def _version(cx, sid, ver, content, milestone, actor, restored_from=None, file_sha256=None):
    c = jd(content)
    cx.execute('insert into section_version(section_id,ver,content,hash,milestone,created_by,restored_from,file_sha256) values(?,?,?,?,?,?,?,?)',
               (sid, ver, c, hashlib.sha256(c.encode()).hexdigest(), milestone, actor, restored_from, file_sha256))


FILE_COLS = 'a.file_name, a.size file_size'
FILE_JOIN = 'left join attachment a on a.sha256=v.file_sha256'


@r.get('/reports/{rid}')
def get_report(rid: int, u=Depends(current_user)):
    cx = connect()
    try:
        rep = _report(cx, u, rid)
        secs = rows(cx, '''select s.id, s.chapter_id, s.seq, s.code, s.title, s.guide, s.kind, s.dept_code, s.writer, w.name writer_name,
                             s.reviewer, v.name reviewer_name, s.due_date, s.status, s.current_ver
                           from section s join chapter c on c.id=s.chapter_id
                           left join app_user w on w.account=s.writer left join app_user v on v.account=s.reviewer
                           where c.report_id=? order by c.seq, s.seq''', rid)
        chs = rows(cx, 'select id, seq, title, guide from chapter where report_id=? order by seq', rid)
        for c in chs:
            c['sections'] = [{**s, 'can': caps(u, S_ACTS, rep, s)} for s in secs if s['chapter_id'] == c['id']]
        rep['chapters'] = chs
        rep['progress'] = {st: sum(s['status'] == st for s in secs) for st in ('draft', 'submitted', 'approved', 'frozen')}
        return _out(u, rep)
    finally:
        cx.close()


@r.patch('/reports/{rid}')
def update_report(rid: int, b: ReportPatch, u=Depends(current_user)):
    ch = b.model_dump(exclude_unset=True)
    with tx() as cx:
        rep = _report(cx, u, rid)
        need(can(u, 'report.manage', rep))
        if 'owner' in ch:
            need(can(u, 'report.reassign', rep), '只有 admin 可以更換專案經理')
            ch['owner'] = ch['owner'].lower()
            _pm(cx, ch['owner'], u)
        if ch.get('due_date'):
            ch['due_date'] = ch['due_date'].isoformat()
        if ch:
            cx.execute(f'update report set {",".join(f"{k}=?" for k in ch)} where id=?', (*ch.values(), rid))
            log(cx, u['account'], 'report_update', 'report', rid, ch)
    return get_report(rid, u)


@r.delete('/reports/{rid}')
def delete_report(rid: int, u=Depends(current_user)):
    with tx() as cx:
        rep = _report(cx, u, rid)
        need(can(u, 'report.delete', rep), '只有 admin，或草稿階段的專案經理可以刪除')
        if rep['status'] != 'drafting':
            raise err(409, 'bad_state', '已送核定或定版的報告不能刪除')
        sids = f'select s.id from section s join chapter c on c.id=s.chapter_id where c.report_id={int(rid)}'
        cx.execute(f"delete from approval_step where approval_id in (select id from approval where target_type='section' and target_id in ({sids}))")
        cx.execute(f"delete from approval where target_type='section' and target_id in ({sids})")
        eids = f'select id from edition where report_id={int(rid)}'
        cx.execute(f"delete from approval_step where approval_id in (select id from approval where target_type='edition' and target_id in ({eids}))")
        cx.execute(f"delete from approval where target_type='edition' and target_id in ({eids})")
        cx.execute('delete from edition where report_id=?', (rid,))
        cx.execute('delete from report where id=?', (rid,))
        log(cx, u['account'], 'report_delete', 'report', rid, {'title': rep['title']})
    return {'ok': True}


@r.put('/sections/{sid}/assign')
def assign(sid: int, b: Assign, u=Depends(current_user)):
    ch = b.model_dump(exclude_unset=True)
    with tx() as cx:
        rep, s = _section(cx, u, sid)
        need(can(u, 'report.manage', rep), '只有這份報告的專案經理或 admin 可以指派')
        for k in ('writer', 'reviewer'):
            if ch.get(k):
                ch[k] = ch[k].lower()
                _user(cx, ch[k])
        if ch.get('due_date'):
            ch['due_date'] = ch['due_date'].isoformat()
        if ch:
            cx.execute(f'update section set {",".join(f"{k}=?" for k in ch)} where id=?', (*ch.values(), sid))
            log(cx, u['account'], 'section_assign', 'section', sid, ch)
            due = ch.get('due_date', s['due_date'])
            for k, role in (('writer', '撰稿人'), ('reviewer', '審稿人')):
                if ch.get(k) and ch[k] != s[k]:
                    queue(cx, 'assign', [ch[k]], f'指派{role}：{section_label(s, rep)}',
                          [f'{u["name"]} 指派你擔任「{section_label(s, rep)}」的{role}。',
                           f'截止日：{due}' if due else '截止日：未設定'], f'/sections/{sid}', actor=u['account'])
    return get_section(sid, u, meta_only=True)


@r.get('/sections/{sid}')
def get_section(sid: int, u=Depends(current_user), meta_only: bool = False):
    cx = connect()
    try:
        rep, s = _section(cx, u, sid)
        s['can'] = caps(u, S_ACTS + ('section.approve',), rep, s)
        s['report'] = {'id': rep['id'], 'title': rep['title'], 'status': rep['status']}
        s['lock'] = lock_info(cx, s, u['account'])
        a = s['_approval']
        if a:
            st = current_step(cx, a['id'])
            who = st and row(cx, 'select name from app_user where account=?', st['assignee'])
            s['approval'] = {'id': a['id'], 'ver': a['ver'], 'started_by': a['started_by'], 'started_at': a['started_at'],
                             'assignee': st and st['assignee'], 'assignee_name': who and who['name'], 'proxy_for': s['_proxy_for']}
        else:
            s['approval'] = None
        for k in ('lock_by', 'lock_at'):
            s.pop(k)
        _clean(s)
        if not meta_only:
            need(s['can']['read'], 'admin 預設不看章節內容；請由專案經理或撰稿人開啟')
            v = row(cx, f'select v.content, {FILE_COLS} from section_version v {FILE_JOIN} where v.section_id=? and v.ver=?', sid, s['current_ver'])
            s['content'] = jl(v['content'])
            s['file'] = {'name': v['file_name'], 'size': v['file_size']} if v['file_name'] else None
        return s
    finally:
        cx.close()


@r.put('/sections/{sid}/content')
def save_content(sid: int, b: Content, u=Depends(current_user)):
    if b.content.get('type') != 'doc' or b.milestone not in ('auto', 'manual'):
        raise err(400, 'bad_content', '內容格式不正確')
    with tx() as cx:
        rep, s = _section(cx, u, sid)
        need(can(u, 'section.edit', rep, s), '你不能編輯這一節（不是撰稿人或狀態不是草稿）')
        if s['kind'] == 'upload':
            raise err(400, 'upload_section', '這一節要上傳 Word 檔，不能線上編輯')
        _hold_lock(cx, u, s)
        if b.base_ver != s['current_ver']:
            raise err(409, 'version_conflict', f'這一節已經有新版本（v{s["current_ver"]}），請重新載入')
        last = row(cx, 'select hash from section_version where section_id=? and ver=?', sid, s['current_ver'])
        if hashlib.sha256(jd(b.content).encode()).hexdigest() == last['hash']:
            return {'ver': s['current_ver'], 'changed': False}
        ver = s['current_ver'] + 1
        _version(cx, sid, ver, b.content, b.milestone, u['account'])
        cx.execute('update section set current_ver=? where id=?', (ver, sid))
        log(cx, u['account'], 'section_save', 'section', sid, {'ver': ver, 'milestone': b.milestone})
    return {'ver': ver, 'changed': True}


@r.post('/sections/{sid}/restore')
def restore(sid: int, b: Restore, u=Depends(current_user)):
    """把舊版內容存成新的一版（不改寫歷史）；條件同編輯。"""
    with tx() as cx:
        rep, s = _section(cx, u, sid)
        need(can(u, 'section.edit', rep, s), '你不能編輯這一節（不是撰稿人或狀態不是草稿）')
        _hold_lock(cx, u, s)
        if b.base_ver != s['current_ver']:
            raise err(409, 'version_conflict', f'這一節已經有新版本（v{s["current_ver"]}），請重新載入')
        old = row(cx, 'select content, hash, file_sha256 from section_version where section_id=? and ver=?', sid, b.ver)
        if not old:
            raise err(404, 'not_found', f'沒有第 {b.ver} 版')
        last = row(cx, 'select hash, file_sha256 from section_version where section_id=? and ver=?', sid, s['current_ver'])
        if (old['hash'], old['file_sha256']) == (last['hash'], last['file_sha256']):
            return {'ver': s['current_ver'], 'changed': False}
        ver = s['current_ver'] + 1
        _version(cx, sid, ver, jl(old['content']), 'restore', u['account'], b.ver, old['file_sha256'])
        cx.execute('update section set current_ver=? where id=?', (ver, sid))
        log(cx, u['account'], 'section_restore', 'section', sid, {'ver': ver, 'from': b.ver})
    return {'ver': ver, 'changed': True}


@r.get('/sections/{sid}/versions')
def versions(sid: int, u=Depends(current_user)):
    cx = connect()
    try:
        rep, s = _section(cx, u, sid)
        need(can(u, 'section.read', rep, s))
        return rows(cx, f'select v.ver, v.milestone, v.restored_from, v.created_by, v.created_at, {FILE_COLS} from section_version v {FILE_JOIN} '
                        'where v.section_id=? order by v.ver desc', sid)
    finally:
        cx.close()


@r.get('/sections/{sid}/versions/{ver}')
def version(sid: int, ver: int, u=Depends(current_user)):
    cx = connect()
    try:
        rep, s = _section(cx, u, sid)
        need(can(u, 'section.read', rep, s))
        v = row(cx, 'select ver, content, milestone, restored_from, created_by, created_at from section_version where section_id=? and ver=?', sid, ver)
        if not v:
            raise err(404, 'not_found', f'沒有第 {ver} 版')
        v['content'] = jl(v['content'])
        return v
    finally:
        cx.close()


@r.get('/sections/{sid}/diff')
def version_diff(sid: int, a: int, b: int, u=Depends(current_user)):
    """比較同一節的兩個版本（a＝舊、b＝新）。"""
    cx = connect()
    try:
        rep, s = _section(cx, u, sid)
        need(can(u, 'section.read', rep, s))
        vs = {v['ver']: v for v in rows(cx, 'select ver, content, created_by, created_at from section_version where section_id=? and ver in (?,?)', sid, a, b)}
        for x in (a, b):
            if x not in vs:
                raise err(404, 'not_found', f'沒有第 {x} 版')
        out = diff(jl(vs[a]['content']), jl(vs[b]['content']))
        out['a'] = {k: vs[a][k] for k in ('ver', 'created_by', 'created_at')}
        out['b'] = {k: vs[b][k] for k in ('ver', 'created_by', 'created_at')}
        return out
    finally:
        cx.close()


def build_report(cx, rep, vers=None, draft_by=None):
    """產生整本 Word。vers＝{節 id: 版本}（整本核定用各節的核可版）；沒給就用各節目前版本。"""
    tpl = row(cx, 'select docx_path from template where id=?', rep['template_id'])
    chs = rows(cx, 'select id, title from chapter where report_id=? order by seq', rep['id'])
    for c in chs:
        c['sections'] = rows(cx, 'select id, title, kind, current_ver from section where chapter_id=? order by seq', c['id'])
        for s in c['sections']:
            v = row(cx, 'select content, file_sha256 from section_version where section_id=? and ver=?',
                    s['id'], (vers or {}).get(s['id'], s['current_ver']))
            s['content'] = jl(v['content'])
            s['file'] = v['file_sha256'] and attachment_path(v['file_sha256'])
    images = {x['sha256']: attachment_path(x['sha256']) for x in rows(cx, '''select distinct sa.sha256 from section_attachment sa
              join section s on s.id=sa.section_id join chapter c on c.id=s.chapter_id where c.report_id=? and sa.kind='image' ''', rep['id'])}
    return build(tpl['docx_path'], rep, chs, draft_by=draft_by, images=images)


@r.get('/sections/{sid}/diff-prev')
def diff_prev(sid: int, u=Depends(current_user)):
    """與去年（沿用來源）最後一次定版的內容比較。"""
    cx = connect()
    try:
        rep, s = _section(cx, u, sid)
        need(can(u, 'section.read', rep, s))
        p = s['prev_section_id'] and row(cx, '''select s.id, s.title, c.report_id, r.title report_title from section s
                                                 join chapter c on c.id=s.chapter_id join report r on r.id=c.report_id where s.id=?''', s['prev_section_id'])
        ed = p and last_frozen(cx, p['report_id'])
        pv = ed and jl(ed['section_vers']).get(str(p['id']))
        old = pv and row(cx, 'select content, created_by, created_at from section_version where section_id=? and ver=?', p['id'], pv)
        if not old:
            raise err(404, 'not_found', '這一節沒有可比較的去年內容')
        cur = row(cx, 'select ver, content, created_by, created_at from section_version where section_id=? and ver=?', sid, s['current_ver'])
        out = diff(jl(old['content']), jl(cur['content']))
        out['a'] = {'ver': None, 'label': f"去年定版（{p['report_title']} {ed['label']}）", 'created_by': old['created_by'], 'created_at': ed['frozen_at']}
        out['b'] = {k: cur[k] for k in ('ver', 'created_by', 'created_at')}
        return out
    finally:
        cx.close()


@r.get('/reports/{rid}/export.docx')
def export(rid: int, request: Request, u=Depends(current_user)):
    with tx() as cx:
        rep = _report(cx, u, rid)
        need(can(u, 'report.export', rep), '只有這份報告的專案經理可以匯出')
        log(cx, u['account'], 'report_export', 'report', rid, {'mode': 'draft'}, request.client and request.client.host)
        data = build_report(cx, rep, draft_by=u['name'])
    return Response(data, media_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document',
                    headers={'Content-Disposition': f"attachment; filename*=UTF-8''report-{rid}-draft.docx"})
