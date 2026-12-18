"""簽核路線（flow_def）的管理：只有 admin。scope='section' 是章節送審，scope='edition' 是整本核定。

一條路線 = 報告類型 ＋ 部門（null＝該類型所有部門的預設）＋ 依序的關卡。
關卡是帳號，或代稱 $reviewer（該節審稿人）、$owner（該報告專案經理）。
送審時找「類型＋部門」→「類型＋不分部門」→ 系統預設（$reviewer → $owner），見 approvals._route。
整本核定的路線只分報告類型（不分部門），代稱 $owner（專案經理）、$owner_manager（專案經理的主管）；
沒有設定時預設「專案經理的主管」，見 editions.route。
改路線只影響之後的送審；已送審的照送審當時的關卡走完。
"""
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from .audit import log
from .auth import current_user
from .db import connect, jd, jl, row, rows, tx
from .errors import err, need
from .perm import can
from .editions import DEFAULT as ED_DEFAULT, TOKENS as ED_TOKENS

r = APIRouter()
TOKENS = {'$reviewer': '該節審稿人', '$owner': '專案經理'}
DEFAULT = ['$reviewer', '$owner']
SCOPES = {'section': (TOKENS, DEFAULT), 'edition': (ED_TOKENS, ED_DEFAULT)}
ALL_TOKENS = {**TOKENS, **ED_TOKENS}


class FlowIn(BaseModel):
    scope: str = 'section'
    report_type: str
    dept_code: str | None = None
    steps: list[str]


def _out(cx, f, users=None):
    users = users if users is not None else {u['account']: u for u in rows(cx, 'select account, name, active from app_user')}
    f['steps'] = jl(f['steps'])
    f['step_names'] = [ALL_TOKENS.get(s) or (users[s]['name'] if s in users else s) for s in f['steps']]
    f['problems'] = [s for s in f['steps'] if s not in ALL_TOKENS and not (s in users and users[s]['active'])]
    return f


def _clean(cx, b: FlowIn):
    rt = b.report_type.strip().lower()
    if not row(cx, 'select 1 from report_type where code=?', rt):
        raise err(400, 'bad_type', f'沒有報告類型 {rt}')
    if b.scope not in SCOPES:
        raise err(400, 'bad_scope', '路線種類只有 section（章節送審）與 edition（整本核定）')
    tokens = SCOPES[b.scope][0]
    dept = (b.dept_code or '').strip() or None
    if b.scope == 'edition' and dept:
        raise err(400, 'bad_dept', '整本核定的路線不分部門')
    steps = []
    for s in b.steps:
        s = s.strip()
        if s.startswith('$') and s not in tokens:
            raise err(400, 'bad_steps', f'{s} 不能用在這種路線')
        s = s if s in tokens else s.lower()
        if not s:
            continue
        if s not in tokens and not row(cx, 'select 1 from app_user where account=? and active=1', s):
            raise err(400, 'bad_user', f'找不到啟用中的帳號 {s}')
        if steps and steps[-1] == s:
            raise err(400, 'bad_steps', '相鄰兩關不能是同一人')
        steps.append(s)
    if not steps:
        raise err(400, 'bad_steps', '至少要有一關')
    if len(steps) > 10:
        raise err(400, 'bad_steps', '最多 10 關')
    return rt, dept, steps


def _dup(cx, scope, rt, dept, fid=None):
    if row(cx, "select 1 from flow_def where scope=? and report_type=? and dept_code is ? and id is not ?", scope, rt, dept, fid):
        what = '整本核定' if scope == 'edition' else (dept or '所有部門')
        raise err(409, 'duplicate', f'{rt}／{what} 已經有路線，請直接修改')


@r.get('/flows')
def list_flows(u=Depends(current_user)):
    need(can(u, 'admin'))
    cx = connect()
    try:
        users = {x['account']: x for x in rows(cx, 'select account, name, active from app_user')}
        flows = [_out(cx, f, users) for f in rows(cx, '''select f.id, f.scope, f.report_type, t.name type_name, f.dept_code, f.steps
                                                        from flow_def f left join report_type t on t.code=f.report_type
                                                        order by f.scope desc, t.seq, f.report_type, f.dept_code is not null, f.dept_code''')]
        depts = [d for (d,) in cx.execute('''select dept_code from app_user where dept_code is not null and dept_code<>''
                                              union select dept_code from section where dept_code is not null and dept_code<>''
                                              order by 1''')]
        return {'flows': flows, 'depts': depts, 'tokens': TOKENS, 'default': DEFAULT, 'edition_tokens': ED_TOKENS, 'edition_default': ED_DEFAULT}
    finally:
        cx.close()


@r.post('/flows', status_code=201)
def add_flow(b: FlowIn, u=Depends(current_user)):
    need(can(u, 'admin'))
    with tx() as cx:
        rt, dept, steps = _clean(cx, b)
        _dup(cx, b.scope, rt, dept)
        fid = cx.execute("insert into flow_def(report_type, scope, dept_code, steps) values(?,?,?,?)",
                         (rt, b.scope, dept, jd(steps))).lastrowid
        log(cx, u['account'], 'flow_create', 'flow', fid, {'scope': b.scope, 'report_type': rt, 'dept_code': dept, 'steps': steps})
        return _out(cx, row(cx, 'select * from flow_def where id=?', fid))


@r.put('/flows/{fid}')
def update_flow(fid: int, b: FlowIn, u=Depends(current_user)):
    need(can(u, 'admin'))
    with tx() as cx:
        old = row(cx, "select * from flow_def where id=?", fid)
        if not old:
            raise err(404, 'not_found', '找不到這條路線')
        b.scope = old['scope']                      # 種類建立後不能改
        rt, dept, steps = _clean(cx, b)
        _dup(cx, b.scope, rt, dept, fid)
        cx.execute('update flow_def set report_type=?, dept_code=?, steps=? where id=?', (rt, dept, jd(steps), fid))
        log(cx, u['account'], 'flow_update', 'flow', fid,
            {'report_type': rt, 'dept_code': dept, 'steps': steps, 'before': jl(old['steps'])})
        return _out(cx, row(cx, 'select * from flow_def where id=?', fid))


@r.delete('/flows/{fid}', status_code=204)
def delete_flow(fid: int, u=Depends(current_user)):
    need(can(u, 'admin'))
    with tx() as cx:
        old = row(cx, "select * from flow_def where id=?", fid)
        if not old:
            raise err(404, 'not_found', '找不到這條路線')
        cx.execute('delete from flow_def where id=?', (fid,))
        log(cx, u['account'], 'flow_delete', 'flow', fid,
            {'report_type': old['report_type'], 'dept_code': old['dept_code'], 'steps': jl(old['steps'])})
