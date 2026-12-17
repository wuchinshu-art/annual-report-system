from fastapi import APIRouter, Depends
from pydantic import BaseModel
from .audit import log
from .auth import ACCOUNT_RE, current_user
from .db import connect, jd, jl, row, rows, tx
from .errors import err, need
from .passwords import check_policy, hash_pw
from .perm import can

r = APIRouter()
ROLES = {'admin', 'pm'}
COLS = ('account,name,email,dept_code,manager,roles,manual_override,active,synced_at,'
        '(password_hash is not null) has_password,must_change_pw,locked_until')


class UserIn(BaseModel):
    account: str | None = None
    name: str | None = None
    email: str | None = None
    dept_code: str | None = None
    manager: str | None = None
    roles: list[str] | None = None
    manual_override: bool | None = None
    active: bool | None = None
    password: str | None = None            # 只在建立時使用：初始本機密碼


class PasswordSet(BaseModel):
    password: str | None = None            # null = 移除本機密碼，改回用 AD 登入


def _out(u):
    return {**u, 'roles': jl(u['roles']), 'has_password': bool(u['has_password']), 'must_change_pw': bool(u['must_change_pw'])}


@r.get('/users')
def list_users(u=Depends(current_user)):
    """admin 看全部欄位；其他人只拿指派用的清單。"""
    cx = connect()
    try:
        if can(u, 'admin'):
            return [_out(x) for x in rows(cx, f'select {COLS} from app_user order by account')]
        return rows(cx, 'select account,name,dept_code from app_user where active=1 order by account')
    finally:
        cx.close()


def _check(b):
    if b.roles is not None and not set(b.roles) <= ROLES:
        raise err(400, 'bad_role', f'角色只能是 {sorted(ROLES)}')


@r.post('/users', status_code=201)
def create_user(b: UserIn, u=Depends(current_user)):
    """admin 建立帳號（只有 admin 建立的帳號能登入）。給 password 就是本機密碼帳號，第一次登入必須改密碼；不給就用 AD 登入。"""
    need(can(u, 'admin'))
    _check(b)
    if b.password is not None:
        check_policy(b.password)
    acct = (b.account or '').strip().lower()
    if not ACCOUNT_RE.match(acct):
        raise err(400, 'bad_account', '帳號格式不正確')
    with tx() as cx:
        if row(cx, 'select 1 from app_user where account=?', acct):
            raise err(409, 'exists', '帳號已存在')
        cx.execute('insert into app_user(account,name,email,dept_code,manager,roles,manual_override,password_hash,must_change_pw) '
                   'values(?,?,?,?,?,?,?,?,?)',
                   (acct, b.name or acct, b.email, b.dept_code, b.manager, jd(sorted(set(b.roles or []))), int(bool(b.manual_override)),
                    hash_pw(b.password) if b.password else None, int(bool(b.password))))
        log(cx, u['account'], 'user_create', 'user', None, {'account': acct, 'roles': b.roles or [], 'local_password': bool(b.password)})
        return _out(row(cx, f'select {COLS} from app_user where account=?', acct))


@r.put('/users/{account}')
def update_user(account: str, b: UserIn, u=Depends(current_user)):
    need(can(u, 'admin'))
    _check(b)
    ch = b.model_dump(exclude_unset=True, exclude={'account', 'password'})
    if account == u['account'] and (ch.get('active') is False or ('roles' in ch and 'admin' not in ch['roles'])):
        raise err(409, 'self_lockout', '不能停用自己或移除自己的 admin 角色')
    if 'roles' in ch:
        ch['roles'] = jd(sorted(set(ch['roles'])))
    for k in ('manual_override', 'active'):
        if k in ch:
            ch[k] = int(ch[k])
    with tx() as cx:
        if not row(cx, 'select 1 from app_user where account=?', account):
            raise err(404, 'not_found', '找不到使用者')
        if ch:
            cx.execute(f'update app_user set {",".join(f"{k}=?" for k in ch)} where account=?', (*ch.values(), account))
            if ch.get('active') == 0:
                cx.execute('delete from session where account=?', (account,))
            log(cx, u['account'], 'user_update', 'user', None, {'account': account, **ch})
        return _out(row(cx, f'select {COLS} from app_user where account=?', account))



@r.put('/users/{account}/password')
def set_password(account: str, b: PasswordSet, u=Depends(current_user)):
    """admin 設定／重設本機密碼（對方下次登入必須改密碼），或傳 null 移除本機密碼。同時解除鎖定、登出對方所有裝置。"""
    need(can(u, 'admin'))
    if b.password is not None:
        check_policy(b.password)
    me = account == u['account']                  # admin 替自己設：不強制改密碼、不登出自己
    with tx() as cx:
        if not row(cx, 'select 1 from app_user where account=?', account):
            raise err(404, 'not_found', '找不到使用者')
        cx.execute('update app_user set password_hash=?, must_change_pw=?, failed_logins=0, locked_until=null where account=?',
                   (hash_pw(b.password) if b.password else None, int(b.password is not None and not me), account))
        if not me:
            cx.execute('delete from session where account=?', (account,))
        log(cx, u['account'], 'user_password_reset' if b.password else 'user_password_clear', 'user', None, {'account': account})
        return _out(row(cx, f'select {COLS} from app_user where account=?', account))


@r.get('/audit')
def audit(limit: int = 200, actor: str | None = None, u=Depends(current_user)):
    need(can(u, 'admin'))
    cx = connect()
    try:
        q, a = 'select * from audit_log', []
        if actor:
            q, a = q + ' where actor=?', [actor]
        return rows(cx, q + ' order by id desc limit ?', *a, min(limit, 1000))
    finally:
        cx.close()
