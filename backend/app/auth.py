import hashlib, re, secrets
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel
from . import config
from .audit import log
from .db import jd, jl, now, row, tx, connect
from .errors import err
from .passwords import LOCK_MINUTES, MAX_FAILS, check_policy, hash_pw, verify_pw

r = APIRouter()
COOKIE = 'ars_session'
ACCOUNT_RE = re.compile(r'^[a-z0-9._-]{1,64}$')


class Login(BaseModel):
    account: str
    password: str = ''


def _h(token):
    return hashlib.sha256(token.encode()).hexdigest()


def ldap_auth(account, password):
    """以使用者帳密對 bonsai AD 做 LDAP(S) simple bind；成功回傳屬性，失敗回 None。密碼不記錄。"""
    from ldap3 import BASE, Connection, Server
    from ldap3.utils.conv import escape_filter_chars
    if not (password and config.LDAP_URL):
        return None
    srv = Server(config.LDAP_URL, use_ssl=config.LDAP_URL.startswith('ldaps'), connect_timeout=5)
    c = Connection(srv, user=f'{account}@{config.LDAP_DOMAIN}', password=password, raise_exceptions=False)
    try:
        if not c.bind():
            return None
        c.search(config.LDAP_BASE_DN, f'(sAMAccountName={escape_filter_chars(account)})',
                 attributes=['displayName', 'mail', 'department', 'manager', 'memberOf'])
        if not c.entries:
            return None
        e = c.entries[0].entry_attributes_as_dict
        one = lambda k: (e.get(k) or [None])[0]
        manager = None
        if mdn := one('manager'):
            c.search(mdn, '(objectClass=*)', BASE, attributes=['sAMAccountName'])
            manager = str(c.entries[0].sAMAccountName).lower() if c.entries else None
        groups = {g.lower() for g in e.get('memberOf') or []}
        roles = [k for k, g in (('admin', config.LDAP_ADMIN_GROUP), ('pm', config.LDAP_PM_GROUP)) if g and g.lower() in groups]
        return {'name': one('displayName') or account, 'email': one('mail'), 'dept_code': one('department'),
                'manager': manager, 'roles': roles}
    finally:
        c.unbind()


def upsert_user(cx, account, info):
    u = row(cx, 'select * from app_user where account=?', account)
    roles = sorted(set(jl(u['roles']) if u else []) | set(info.get('roles', [])) |
                   ({'admin'} if account in config.ADMIN_ACCOUNTS else set()))
    if u:
        keep = u['manual_override'] or config.AUTH_DEV
        cx.execute('update app_user set name=?, email=coalesce(?,email), dept_code=?, manager=?, roles=?, synced_at=? where account=?',
                   (info.get('name') or u['name'], info.get('email'), u['dept_code'] if keep else info.get('dept_code'),
                    u['manager'] if keep else info.get('manager'), jd(roles), now(), account))
    else:
        cx.execute('insert into app_user(account,name,email,dept_code,manager,roles,synced_at) values(?,?,?,?,?,?,?)',
                   (account, info.get('name') or account, info.get('email'), info.get('dept_code'), info.get('manager'), jd(roles), now()))
    return row(cx, 'select * from app_user where account=?', account)


def _new_session(cx, account):
    token = secrets.token_urlsafe(32)
    exp = (datetime.now(timezone.utc) + timedelta(hours=config.SESSION_HOURS)).isoformat()
    cx.execute('insert into session values(?,?,?)', (_h(token), account, exp))
    return token


@r.post('/auth/login')
def login(body: Login, request: Request, response: Response):
    """只有 admin 建立的帳號能登入（ADMIN_ACCOUNTS 的第一位 admin 例外，首次登入時建立）。
    有本機密碼 → 驗本機密碼；沒有 → 驗 AD（開發模式不驗）。本機密碼連續錯 5 次鎖 15 分鐘。"""
    account, ip = body.account.strip().lower().split('\\')[-1].split('@')[0], request.client.host if request.client else None
    if not ACCOUNT_RE.match(account):
        raise err(400, 'bad_account', '帳號格式不正確')
    u = token = None
    with tx() as cx:
        u = row(cx, 'select * from app_user where account=?', account)
        event, detail = 'login_failed', {}
        if u is None and account not in config.ADMIN_ACCOUNTS:
            event = 'login_unknown'                       # 帳號未開通
        elif u and u['locked_until'] and u['locked_until'] > datetime.now(timezone.utc).isoformat():
            event = 'login_locked'
        elif u and u['password_hash']:
            if verify_pw(body.password, u['password_hash']):
                cx.execute('update app_user set failed_logins=0, locked_until=null where account=?', (account,))
                event, detail = 'login', {'method': 'local'}
            else:
                fails = u['failed_logins'] + 1
                lock = (datetime.now(timezone.utc) + timedelta(minutes=LOCK_MINUTES)).isoformat() if fails >= MAX_FAILS else None
                cx.execute('update app_user set failed_logins=?, locked_until=? where account=?',
                           (0 if lock else fails, lock, account))
                detail = {'fails': fails, 'locked': bool(lock)}
        else:
            info = {'name': account} if config.AUTH_DEV else ldap_auth(account, body.password)
            if info is not None:
                if u is None or not config.AUTH_DEV:      # 開發模式不覆蓋 admin 維護的姓名
                    u = upsert_user(cx, account, info)
                event, detail = 'login', {'method': 'dev' if config.AUTH_DEV else 'ad'}
        if event == 'login' and not u['active']:
            event = 'login_inactive'
        if event == 'login':
            token = _new_session(cx, account)
            u = row(cx, 'select * from app_user where account=?', account)
        log(cx, account, event, detail=detail or None, ip=ip)
    if token is None:
        raise err(401, 'login_failed', '帳號或密碼錯誤，或帳號未開通、已停用、暫時鎖定（請洽系統管理員）')
    response.set_cookie(COOKIE, token, httponly=True, secure=config.COOKIE_SECURE, samesite='lax',
                        max_age=config.SESSION_HOURS * 3600, path='/')
    return me_view(u)


@r.post('/auth/logout')
def logout(request: Request, response: Response):
    if t := request.cookies.get(COOKIE):
        with tx() as cx:
            cx.execute('delete from session where token_hash=?', (_h(t),))
    response.delete_cookie(COOKIE, path='/')
    return {'ok': True}


def current_user(request: Request):
    t = request.cookies.get(COOKIE)
    cx = connect()
    try:
        u = t and row(cx, '''select u.* from session s join app_user u using(account)
                             where s.token_hash=? and s.expires_at>? and u.active=1''',
                      _h(t), datetime.now(timezone.utc).isoformat())
    finally:
        cx.close()
    if not u:
        raise err(401, 'unauthenticated', '請先登入')
    if u['must_change_pw'] and request.url.path not in PW_CHANGE_ALLOWED:
        raise err(403, 'must_change_password', '請先修改密碼')
    u['roles'] = jl(u['roles'])
    return u


PW_CHANGE_ALLOWED = {'/api/me', '/api/me/password', '/api/auth/logout'}


def me_view(u):
    roles = u['roles'] if isinstance(u['roles'], list) else jl(u['roles'])
    return {'account': u['account'], 'name': u['name'], 'email': u['email'], 'dept_code': u['dept_code'],
            'roles': roles, 'dev_login': config.AUTH_DEV,
            'has_password': u['password_hash'] is not None, 'must_change_pw': bool(u['must_change_pw'])}


@r.get('/me')
def me(u=Depends(current_user)):
    return me_view(u)


class PasswordChange(BaseModel):
    old_password: str = ''
    new_password: str


@r.post('/me/password')
def change_password(body: PasswordChange, request: Request, u=Depends(current_user)):
    """使用者改自己的本機密碼；AD 帳號的密碼請在 AD 修改。改完登出其他裝置。"""
    if not u['password_hash']:
        raise err(400, 'no_local_password', '這個帳號使用 AD 密碼，請在 AD 修改')
    if not verify_pw(body.old_password, u['password_hash']):
        raise err(400, 'wrong_password', '目前的密碼不正確')
    check_policy(body.new_password)
    if body.new_password == body.old_password:
        raise err(400, 'same_password', '新密碼不能和目前的密碼相同')
    with tx() as cx:
        cx.execute('update app_user set password_hash=?, must_change_pw=0 where account=?', (hash_pw(body.new_password), u['account']))
        cx.execute('delete from session where account=? and token_hash<>?', (u['account'], _h(request.cookies.get(COOKIE, ''))))
        log(cx, u['account'], 'password_change', 'user')
        return me_view(row(cx, 'select * from app_user where account=?', u['account']))
